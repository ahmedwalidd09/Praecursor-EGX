"""Exercise the real news page without starting a feed or contacting a provider."""
import pytest

from praecursor.desktop.pages.news import NewsPage


def test_news_filter_preserves_original_and_source_selection(qt_app, isolated_env):
    page = NewsPage()
    try:
        title = "إعـلان تَوْزِيعات"
        page.update_news({"items": [
            {"title_ar": title, "source": "EGX", "symbols": ["COMI"]},
            {"title": "اعلان توزيعات", "source": "Publisher", "symbols": ["ETEL"]},
        ]})
        page.search_input.setText("اعلان توزيعات")
        assert page.list_view.model().rowCount() == 2
        page._set_bucket("official")
        assert page.list_view.model().rowCount() == 1
        assert page._model.item_at(0)["title_ar"] == title
        page.search_input.setText("etel")
        assert page.list_view.model().rowCount() == 0
        page.search_input.setText("comi")
        assert page.list_view.model().rowCount() == 1
    finally:
        page.close()
        page.deleteLater()


def test_keyboard_news_filter(qt_app, isolated_env, request):
    pytest.importorskip("pytestqt")
    qtbot = request.getfixturevalue("qtbot")
    page = NewsPage()
    qtbot.addWidget(page)
    page.update_news({"items": [{"title": "Bank", "symbols": ["COMI"]}, {"title": "Other"}]})
    qtbot.keyClicks(page.search_input, "comi")
    assert page.list_view.model().rowCount() == 1
    assert page.handle_escape()
    assert page.list_view.model().rowCount() == 2
