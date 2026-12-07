import datetime
import hmac
from decimal import Decimal

import pandas as pd
import psycopg2
import streamlit as st
from psycopg2.extras import RealDictCursor

st.set_page_config(page_title="Tani Salur", page_icon="🌾", layout="wide")

STATUS_PESANAN = ["menunggu", "diproses", "dikirim", "selesai", "ditolak"]


# ---------- Database ----------

@st.cache_resource
def _koneksi():
    c = psycopg2.connect(st.secrets["DATABASE_URL"])
    c.autocommit = True
    return c


def db(sql, args=(), fetch=None):
    for percobaan in (1, 2):
        try:
            with _koneksi().cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, args)
                if fetch == "all":
                    return cur.fetchall()
                if fetch == "one":
                    return cur.fetchone()
                return cur.rowcount
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            _koneksi.clear()
            if percobaan == 2:
                raise


def tampil(sql, args=()):
    df = pd.DataFrame(db(sql, args, fetch="all"))
    for c in df.columns:
        if isinstance(df[c].iloc[0], Decimal):
            df[c] = df[c].astype(float)
    return df


def rp(x):
    return "Rp" + f"{float(x):,.0f}".replace(",", ".")


# ---------- Konsumen ----------

def tab_konsumen():
    st.subheader("Katalog hasil panen")
    df = tampil("""SELECT v.panen_id, v.komoditas, v.petani, pt.desa, v.stok, v.satuan, v.harga_jual
                   FROM v_stok v
                   JOIN panen p ON p.id = v.panen_id
                   JOIN petani pt ON pt.id = p.petani_id
                   WHERE p.status = 'tayang' AND v.stok > 0
                   ORDER BY v.komoditas, v.harga_jual""")
    if df.empty:
        st.info("Belum ada stok tersedia. Cek lagi nanti.")
        return
    st.dataframe(df.drop(columns="panen_id").rename(columns={"harga_jual": "harga/satuan (Rp)"}),
                 hide_index=True)

    st.markdown("#### Pesan sekarang")
    komoditas = st.selectbox("Mau pesan apa?", sorted(df["komoditas"].unique()))
    jumlah = st.number_input("Jumlah (kg)", min_value=1.0, value=100.0, step=10.0)
    cocok = df[(df["komoditas"] == komoditas) & (df["stok"] >= jumlah)]
    if cocok.empty:
        st.warning(f"Tidak ada petani yang sanggup memenuhi {jumlah:g} kg {komoditas}. Coba kurangi jumlahnya.")
        return
    pilihan = {f"{r.petani} ({r.desa}): {rp(r.harga_jual)}/kg, total {rp(r.harga_jual * jumlah)}": int(r.panen_id)
               for r in cocok.itertuples()}
    label = st.selectbox("Pilih petani", list(pilihan))
    with st.form("form_pesan", clear_on_submit=True):
        nama = st.text_input("Nama kamu")
        hp = st.text_input("No. HP / WhatsApp")
        kirim = st.form_submit_button("Pesan")
    if kirim:
        if not nama.strip():
            st.error("Nama wajib diisi.")
            return
        r = db("""INSERT INTO pesanan (nama_pembeli, no_hp, panen_id, jumlah, harga_petani, harga_jual)
                  SELECT %s, %s, v.panen_id, %s, v.harga_petani, v.harga_jual
                  FROM v_stok v JOIN panen p ON p.id = v.panen_id
                  WHERE v.panen_id = %s AND p.status = 'tayang' AND v.stok >= %s
                  RETURNING id""",
               (nama.strip(), hp.strip(), jumlah, pilihan[label], jumlah), fetch="one")
        if r:
            st.success(f"Pesanan berhasil! Nomor pesanan: {r['id']}. Distributor akan menghubungi kamu.")
        else:
            st.error("Pesanan gagal, stok baru saja berubah. Coba lagi.")


# ---------- Petani ----------

def tab_petani():
    st.subheader("Pendaftaran petani")
    with st.form("form_daftar", clear_on_submit=True):
        nama = st.text_input("Nama lengkap")
        desa = st.text_input("Desa")
        daftar = st.form_submit_button("Daftar")
    if daftar:
        if not nama.strip() or not desa.strip():
            st.error("Nama dan desa wajib diisi.")
        elif db("""SELECT id FROM petani WHERE LOWER(nama) = LOWER(%s) AND LOWER(desa) = LOWER(%s)""",
                (nama.strip(), desa.strip()), fetch="one"):
            st.warning("Petani dengan nama dan desa itu sudah terdaftar.")
        else:
            pid = db("INSERT INTO petani (nama, desa) VALUES (%s,%s) RETURNING id",
                     (nama.strip(), desa.strip()), fetch="one")["id"]
            st.success(f"Pendaftaran berhasil! ID petani: {pid}")

    st.subheader("Upload hasil panen")
    petani = db("SELECT id, nama, desa FROM petani ORDER BY nama, id", fetch="all")
    komoditas = db("SELECT id, nama, satuan FROM komoditas ORDER BY nama", fetch="all")
    if not petani:
        st.info("Belum ada petani terdaftar. Daftar dulu di atas.")
        return
    opsi_p = {f"{p['nama']} ({p['desa']}) #{p['id']}": p["id"] for p in petani}
    opsi_k = {k["nama"]: k["id"] for k in komoditas}
    pilih_p = st.selectbox("Siapa kamu?", list(opsi_p))
    with st.form("form_panen", clear_on_submit=True):
        kom = st.selectbox("Komoditas", list(opsi_k))
        jumlah = st.number_input("Jumlah (kg)", min_value=1.0, value=100.0, step=10.0)
        harga = st.number_input("Harga per kg yang kamu minta (Rp)", min_value=0.0, value=8000.0, step=500.0)
        tgl = st.date_input("Tanggal panen", value=datetime.date.today())
        kirim = st.form_submit_button("Kirim ke distributor")
    if kirim:
        db("""INSERT INTO panen (petani_id, komoditas_id, tanggal_panen, jumlah, harga_per_kg)
              VALUES (%s,%s,%s,%s,%s)""", (opsi_p[pilih_p], opsi_k[kom], tgl, jumlah, harga))
        st.success("Panen terkirim. Menunggu persetujuan distributor.")

    st.markdown("#### Riwayat panen")
    riwayat = tampil("""SELECT p.id, k.nama AS komoditas, p.jumlah, p.harga_per_kg, p.tanggal_panen, p.status
                        FROM panen p JOIN komoditas k ON k.id = p.komoditas_id
                        WHERE p.petani_id = %s ORDER BY p.id DESC""", (opsi_p[pilih_p],)) \
        if db("SELECT 1 FROM panen WHERE petani_id = %s", (opsi_p[pilih_p],), fetch="one") else None
    if riwayat is None:
        st.caption("Belum ada panen.")
    else:
        st.dataframe(riwayat, hide_index=True)


# ---------- Distributor ----------

def sama(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


def login_admin():
    if st.session_state.get("admin"):
        return True
    with st.form("form_login"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        masuk = st.form_submit_button("Masuk")
    if masuk:
        ok_u = sama(u, st.secrets["ADMIN_USER"])
        ok_p = sama(p, st.secrets["ADMIN_PASS"])
        if ok_u and ok_p:
            st.session_state["admin"] = True
            st.rerun()
        else:
            st.error("Username atau password salah.")
    return False


def panel_distributor():
    if st.button("Keluar"):
        st.session_state["admin"] = False
        st.rerun()

    t_panen, t_pesanan, t_margin, t_ringkas, t_petani = st.tabs(
        ["Persetujuan panen", "Pesanan", "Margin", "Ringkasan", "Kelola petani"])

    with t_panen:
        menunggu = db("""SELECT p.id, pt.nama AS petani, pt.desa, k.nama AS komoditas, p.jumlah, p.harga_per_kg
                         FROM panen p JOIN petani pt ON pt.id = p.petani_id
                         JOIN komoditas k ON k.id = p.komoditas_id
                         WHERE p.status = 'menunggu' ORDER BY p.id""", fetch="all")
        st.markdown("#### Menunggu persetujuan")
        if not menunggu:
            st.caption("Tidak ada.")
        for r in menunggu:
            c = st.columns([5, 1, 1])
            c[0].write(f"**{r['komoditas']}**, {r['petani']} ({r['desa']}), "
                       f"{float(r['jumlah']):g} kg, minta {rp(r['harga_per_kg'])}/kg")
            if c[1].button("Tayangkan", key=f"t{r['id']}"):
                db("UPDATE panen SET status='tayang' WHERE id=%s", (r["id"],))
                st.rerun()
            if c[2].button("Tolak", key=f"x{r['id']}"):
                db("UPDATE panen SET status='ditolak' WHERE id=%s", (r["id"],))
                st.rerun()

        tayang = db("""SELECT p.id, pt.nama AS petani, k.nama AS komoditas, p.jumlah
                       FROM panen p JOIN petani pt ON pt.id = p.petani_id
                       JOIN komoditas k ON k.id = p.komoditas_id
                       WHERE p.status = 'tayang' ORDER BY p.id DESC""", fetch="all")
        with st.expander(f"Sedang tayang di katalog ({len(tayang)})"):
            for r in tayang:
                c = st.columns([5, 1])
                c[0].write(f"{r['komoditas']}, {r['petani']}, {float(r['jumlah']):g} kg")
                if c[1].button("Turunkan", key=f"d{r['id']}"):
                    db("UPDATE panen SET status='ditolak' WHERE id=%s", (r["id"],))
                    st.rerun()

    with t_pesanan:
        aktif = db("""SELECT s.id, s.tanggal_pesan, s.nama_pembeli, s.no_hp, k.nama AS komoditas, s.jumlah,
                             pt.nama AS petani, pt.desa, s.jumlah * s.harga_jual AS total,
                             s.jumlah * (s.harga_jual - s.harga_petani) AS untung, s.status
                      FROM pesanan s JOIN panen p ON p.id = s.panen_id
                      JOIN petani pt ON pt.id = p.petani_id
                      JOIN komoditas k ON k.id = p.komoditas_id
                      WHERE s.status NOT IN ('selesai', 'ditolak')
                      ORDER BY s.tanggal_pesan""", fetch="all")
        st.markdown("#### Pesanan aktif")
        if not aktif:
            st.caption("Tidak ada pesanan aktif.")
        for r in aktif:
            c = st.columns([5, 2, 1])
            c[0].write(f"**#{r['id']} {r['nama_pembeli']}** ({r['no_hp']}), {r['komoditas']} "
                       f"{float(r['jumlah']):g} kg dari {r['petani']} ({r['desa']}), "
                       f"total {rp(r['total'])}, untung {rp(r['untung'])}")
            baru = c[1].selectbox("Status", STATUS_PESANAN, index=STATUS_PESANAN.index(r["status"]),
                                  key=f"s{r['id']}", label_visibility="collapsed")
            if c[2].button("Simpan", key=f"b{r['id']}"):
                db("UPDATE pesanan SET status=%s WHERE id=%s", (baru, r["id"]))
                st.rerun()

    with t_margin:
        sekarang = float(db("SELECT nilai FROM pengaturan WHERE kunci='margin_persen'", fetch="one")["nilai"])
        baru = st.number_input("Margin keuntungan (%)", min_value=0.0, max_value=200.0, value=sekarang, step=1.0)
        if st.button("Simpan margin"):
            db("UPDATE pengaturan SET nilai=%s WHERE kunci='margin_persen'", (baru,))
            st.success(f"Margin diubah menjadi {baru:g}%.")

    with t_ringkas:
        r = db("""SELECT COUNT(*) AS n, COALESCE(SUM(jumlah), 0) AS kg,
                         COALESCE(SUM(jumlah * harga_jual), 0) AS omzet,
                         COALESCE(SUM(jumlah * harga_petani), 0) AS bayar_petani,
                         COALESCE(SUM(jumlah * (harga_jual - harga_petani)), 0) AS untung
                  FROM pesanan WHERE status <> 'ditolak'""", fetch="one")
        c = st.columns(4)
        c[0].metric("Pesanan", r["n"])
        c[1].metric("Total kg", f"{float(r['kg']):g}")
        c[2].metric("Omzet", rp(r["omzet"]))
        c[3].metric("Untung distributor", rp(r["untung"]))
        if r["n"]:
            st.markdown("#### Per komoditas")
            st.dataframe(tampil("""SELECT k.nama AS komoditas, COUNT(*) AS pesanan, SUM(s.jumlah) AS total_kg,
                                          ROUND(SUM(s.jumlah * s.harga_jual)) AS omzet,
                                          ROUND(SUM(s.jumlah * (s.harga_jual - s.harga_petani))) AS untung
                                   FROM pesanan s JOIN panen p ON p.id = s.panen_id
                                   JOIN komoditas k ON k.id = p.komoditas_id
                                   WHERE s.status <> 'ditolak'
                                   GROUP BY k.nama ORDER BY omzet DESC"""), hide_index=True)

    with t_petani:
        df = tampil("""SELECT pt.id, pt.nama, pt.desa,
                              (SELECT COUNT(*) FROM panen p WHERE p.petani_id = pt.id) AS jumlah_panen
                       FROM petani pt ORDER BY pt.nama, pt.id""")
        st.dataframe(df, hide_index=True)
        kosong = df[df["jumlah_panen"] == 0]
        st.write(f"Petani tanpa panen: **{len(kosong)}**")
        if len(kosong):
            yakin = st.checkbox("Saya yakin menghapus semua petani tanpa panen")
            if st.button("Hapus petani tanpa panen") and yakin:
                n = db("""DELETE FROM petani pt
                          WHERE NOT EXISTS (SELECT 1 FROM panen p WHERE p.petani_id = pt.id)
                            AND NOT EXISTS (SELECT 1 FROM users u WHERE u.petani_id = pt.id)""")
                st.success(f"{n} petani dihapus.")
                st.rerun()


# ---------- Halaman utama ----------

st.title("🌾 Tani Salur")
st.caption("Menghubungkan petani, distributor, dan konsumen.")

tab1, tab2, tab3 = st.tabs(["Katalog & Pesan", "Petani", "Distributor"])
with tab1:
    tab_konsumen()
with tab2:
    tab_petani()
with tab3:
    if login_admin():
        panel_distributor()
