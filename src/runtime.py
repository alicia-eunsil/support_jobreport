"""Streamlit-only cache boundary. Domain and API code do not depend on Streamlit."""

import os

import streamlit as st

from .config import SOURCES
from .kosis import KosisClient


def api_key() -> str:
    value = os.environ.get("KOSIS_API_KEY", "")
    if value:
        return value.strip()
    try:
        return str(st.secrets.get("KOSIS_API_KEY", "")).strip()
    except (FileNotFoundError, KeyError):
        return ""


def access_password() -> str:
    try:
        value = st.secrets.get("APP_PASSWORD", os.environ.get("APP_PASSWORD", ""))
    except (FileNotFoundError, KeyError):
        value = os.environ.get("APP_PASSWORD", "")
    return value if isinstance(value, str) and value.strip() else ""


@st.cache_resource(show_spinner=False)
def client(key: str) -> KosisClient:
    return KosisClient(key)


@st.cache_data(ttl=86400, max_entries=32, show_spinner=False)
def metadata(key: str, source_id: str):
    source = SOURCES[source_id]
    connection = client(key)
    return connection.metadata(source, "ITM")[0], connection.metadata(source, "PRD")[0]


@st.cache_data(ttl=3600, max_entries=128, show_spinner=False)
def data(key: str, source_id: str, params: dict):
    return client(key).data(SOURCES[source_id], params)
