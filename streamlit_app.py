import streamlit as st
import psycopg2
from psycopg2.extras import RealDictCursor
import pandas as pd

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
        except psycopg2.OperationalError:
            _koneksi.clear()
            if percobaan == 2:
                raise

def tampil(sql, args=()):
    return pd.DataFrame(db(sql, args, fetch="all"))
  
