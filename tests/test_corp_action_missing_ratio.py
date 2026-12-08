import pytest

from vfinance import _dnse, models, utils


@pytest.mark.parametrize(
    ("name", "title", "action_type", "amount"),
    [
        (
            "Th\u01b0\u1edfng c\u1ed5 phi\u1ebfu",
            "Th\u01b0\u1edfng c\u1ed5 phi\u1ebfu",
            utils.BONUS_SHARES,
            None,
        ),
        (
            "Tr\u1ea3 c\u1ed5 t\u1ee9c b\u1eb1ng c\u1ed5 phi\u1ebfu",
            "Tr\u1ea3 c\u1ed5 t\u1ee9c b\u1eb1ng c\u1ed5 phi\u1ebfu",
            utils.STOCK_DIVIDEND,
            None,
        ),
        (
            "Ph\u00e1t h\u00e0nh th\u00eam",
            "Ph\u00e1t h\u00e0nh th\u00eam cho c\u1ed5 \u0111\u00f4ng chi\u1ebfn l\u01b0\u1ee3c "
            "gi\u00e1 10000 \u0111\u1ed3ng/CP",
            utils.ISSUE_SHARES,
            10000.0,
        ),
    ],
)
def test_missing_share_ratio_defaults_to_one_percent(
    name: str,
    title: str,
    action_type: utils.CorpActionType,
    amount: float | None,
) -> None:
    action = _dnse._parse_corp_action(
        {
            "symbol": "FPT",
            "name": name,
            "title": title,
            "url": "",
            "exRightsDate": "2026-12-02T00:00:00+07:00",
            "recordDate": "2026-12-03T00:00:00+07:00",
            "actionDate": None,
        },
        models.SymbolInfo(exchange="HOSE", symbol="FPT", name="FPT", overview=""),
    )

    assert action.action_type == action_type
    assert action.amount == amount
    assert action.ratio == pytest.approx(0.01)
