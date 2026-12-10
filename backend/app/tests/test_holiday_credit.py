from datetime import date, datetime

import pytest
import services.spreadsheet_processor as spreadsheet_processor
from services.payroll import persist_payroll_records
from services.spreadsheet_processor import (
    REGULAR_HOLIDAY_CREDIT_HOURS,
    REGULAR_HOLIDAY_MIN_PREVIOUS_SATURDAY_HOURS,
    _get_employee_records,
)

from tests.helpers import PROJECT, attendance_df, create_employee

# Mon Nov 23 - Sat Nov 28, then Mon Nov 30 (Bonifacio Day) - Sat Dec 5.
PREVIOUS_WEEK = (datetime(2026, 11, 23), datetime(2026, 11, 28))
HOLIDAY_WEEK = (datetime(2026, 11, 30), datetime(2026, 12, 5))
MONDAY_HOLIDAY = date(2026, 11, 30)
FULL_SATURDAY_HOURS = 5.5
PEOPLE = [("1001", "Alice Active")]


def stub_hours(monkeypatch, saturday_hours: float):
    """Full weekdays, `saturday_hours` on Saturdays, absent on the holiday."""

    async def fake_get_hours(*, date, **kwargs):
        if date.date() == MONDAY_HOLIDAY:
            return 0.0, 0.0, "No", None
        if date.weekday() == 5:
            return saturday_hours, 0.0, "No", None
        return 8.0, 0.0, "No", None

    monkeypatch.setattr(spreadsheet_processor, "get_hours", fake_get_hours)


async def process_week(db, week):
    start, end = week
    return await _get_employee_records(
        attendance_df(PEOPLE),
        PROJECT,
        start,
        end,
        "08:00",
        "17:00",
        True,  # project works Saturdays
        "14:00",
        False,
        False,
        db,
    )


async def holiday_hours_after_saturday(db, client, monkeypatch, saturday_hours):
    await create_employee(client, employee_id="1001", full_name="Alice Active")
    response = await client.post(
        "/api/holidays",
        json={"date": "2026-11-30", "name": "Bonifacio Day", "type": "regular"},
    )
    assert response.status_code == 201, response.text
    stub_hours(monkeypatch, saturday_hours)

    # The previous work day (Saturday) lives in last week's sheet, so it has
    # to come from persisted attendance rather than the current batch.
    await persist_payroll_records(await process_week(db, PREVIOUS_WEEK), db)

    records = await process_week(db, HOLIDAY_WEEK)
    (holiday,) = [r for r in records if r.date == MONDAY_HOLIDAY]
    return holiday.work_hours


@pytest.mark.parametrize(
    "saturday_hours",
    [FULL_SATURDAY_HOURS, REGULAR_HOLIDAY_MIN_PREVIOUS_SATURDAY_HOURS],
)
async def test_monday_holiday_is_credited_after_enough_saturday_hours(
    db, client, monkeypatch, saturday_hours
):
    hours = await holiday_hours_after_saturday(db, client, monkeypatch, saturday_hours)
    assert hours == REGULAR_HOLIDAY_CREDIT_HOURS


@pytest.mark.parametrize("saturday_hours", [0.0, 2.5])
async def test_monday_holiday_is_not_credited_after_short_saturday(
    db, client, monkeypatch, saturday_hours
):
    hours = await holiday_hours_after_saturday(db, client, monkeypatch, saturday_hours)
    assert hours == 0.0
