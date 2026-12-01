import json

from proxy import recommend, sidebar_order
from proxy.maintenance_socket import SIDEBAR_ORDER_PATH, _route, validate_sidebar_order


def test_sidebar_order_survives_recommendation_refresh_and_isolates_accounts(tmp_path, monkeypatch):
    user = "paired-user"
    hot = "recommend:hot"
    chart = "online:playlist:public:lx:tx:chart:1"
    daily = "native-daily"
    legacy_file = tmp_path / "legacy.json"
    monkeypatch.setenv("FNMUSIC_SIDEBAR_LEGACY_ORDER_FILE", str(legacy_file))
    legacy_file.write_text(json.dumps({
        "version": 1, "userGuid": user, "fixedGuid": daily,
        "items": [{"guid": daily, "visible": False}],
    }))

    def load(day, account, *, chart_available=True, complete=True, extra=()):
        hot_guid = recommend.hot_playlist_guid(day, account)
        entries = [(hot_guid, "热门推荐"), *extra]
        if chart_available:
            entries.append((chart, "QQ 热歌榜"))
        entries.append((daily, "每日30首"))
        payload = {"total": len(entries), "list": [{"guid": guid, "name": name} for guid, name in entries]}
        sidebar_order.apply_sidebar_order(payload, tmp_path, account, recommend.online_playlist_kind, complete=complete)
        return payload["total"], [item["name"] for item in payload["list"]]

    def view(account=user):
        return sidebar_order.manage(tmp_path, {"user_guid": account})[1]

    def save(revision, ids, hidden=()):
        return sidebar_order.manage(tmp_path, validate_sidebar_order({
            "user_guid": user, "revision": revision, "ids": ids, "hidden": list(hidden),
        }))

    assert _route("POST", SIDEBAR_ORDER_PATH)
    assert not _route("GET", SIDEBAR_ORDER_PATH)
    assert load("20261201", user) == (2, ["热门推荐", "QQ 热歌榜"])
    start = view()
    assert [item["id"] for item in start["items"]] == [hot, chart, daily]
    assert not start["items"][-1]["visible"]
    assert save(start["revision"], [hot, daily, chart])[0] == 200
    legacy_file.write_text(json.dumps({
        "version": 1, "userGuid": user, "fixedGuid": daily,
        "items": [{"guid": hot}, {"guid": chart}, {"guid": daily, "visible": False}],
    }))
    assert save(start["revision"], [hot, chart, daily])[0] == 409
    assert load("20261202", user, extra=[("new-native", "新歌单")]) == (
        4, ["热门推荐", "新歌单", "每日30首", "QQ 热歌榜"])
    assert load("20261202", user, chart_available=False, complete=False) == (2, ["热门推荐", "每日30首"])
    assert chart in [item["id"] for item in view()["items"]]
    load("20261202", user, chart_available=False)
    assert save(view()["revision"], [daily, hot])[0] == 200
    assert load("20261203", user) == (3, ["每日30首", "热门推荐", "QQ 热歌榜"])
    assert not view("different-user")["items"]
    assert load("20261203", "different-user") == (3, ["热门推荐", "QQ 热歌榜", "每日30首"])
    assert not view("shared")["items"]
