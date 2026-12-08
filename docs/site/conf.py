"""Sphinx configuration of the documentation site. Build it with `make site` from the root folder."""

REPO = "https://github.com/Vyjill/zerodsp"

project = "ZeroDSP : Open Source ADMARK AD42/AD442 control"
html_title = "ZeroDSP"

extensions = ["myst_parser", "sphinx_copybutton", "sphinx_design", "sphinx.ext.extlinks"]
exclude_patterns = ["_build"]

myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3
numfig = True

# {repo}`docs/wire-format.md` links a file or folder of the repository on GitHub.
extlinks = {"repo": (f"{REPO}/blob/main/%s", "%s")}

copybutton_exclude = ".linenos, .gp, .go"

html_theme = "pydata_sphinx_theme"
html_static_path = ["_static"]
html_css_files = ["admark.css"]
html_show_sourcelink = False
html_show_copyright = False
html_context = {
    "github_user": "Vyjill",
    "github_repo": "zerodsp",
    "github_version": "main",
    "doc_path": "docs/site",
}
html_theme_options = {
    "github_url": REPO,
    "use_edit_page_button": True,
    "show_toc_level": 2,
    "header_links_before_dropdown": 7,
    "navigation_with_keys": False,
    "secondary_sidebar_items": ["page-toc", "edit-this-page"],
    "footer_start": [],
    "footer_end": ["sphinx-version", "theme-version"],
}
