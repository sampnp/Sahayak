"""Lets one page open another. app.py registers the pages on every run."""

import streamlit as st

_pages: dict[str, st.Page] = {}


def register(name: str, page: st.Page) -> st.Page:
    _pages[name] = page
    return page


def go_to(name: str) -> None:
    """Open a registered page (st.switch_page needs the Page object, not its name)."""
    st.switch_page(_pages[name])
