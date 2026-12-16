"""Registration: a draft and a completed record survive a process restart."""
from __future__ import annotations

from python_backend.registration import RegistrationStore, normalize_phone


def test_phone_normalisation():
    assert normalize_phone("01012345678") == "+201012345678"
    assert normalize_phone("+20 101 234 5678") == "+201012345678"
    assert normalize_phone("1012345678") == "+201012345678"
    assert normalize_phone("12345") is None
    assert normalize_phone("") is None


def test_full_registration_flow_persists_in_sqlite(tmp_path):
    db = str(tmp_path / "reg.db")
    store = RegistrationStore(db_path=db)

    assert "اسمك" in store.start("s1", channel="whatsapp", external_user_id="2010")["reply"]
    assert "رقم الموبايل" in store.step("s1", "محمد أحمد علي")["reply"]
    bad_phone = store.step("s1", "123")["reply"]
    assert "الرقم مش واضح" in bad_phone
    # 16 Dec: the reply to a short number keeps its words, and shows a full example.
    assert "يبدأ بـ 01" in bad_phone and "01012345678" in bad_phone
    assert "المحافظة" in store.step("s1", "01012345678")["reply"]
    assert "مساحة" in store.step("s1", "الجيزة")["reply"]
    assert "محاصيل" in store.step("s1", "5")["reply"]
    summary = store.step("s1", "طماطم وذرة")
    assert "تأكيد" in summary["reply"]

    done = store.step("s1", "تأكيد")
    assert done["done"] is True
    assert done["registration"]["registration_id"] == "BIO-1001"
    assert done["registration"]["phone"] == "+201012345678"

    # A brand new store on the same file sees the record: it is not in process memory.
    reopened = RegistrationStore(db_path=db)
    confirmed = reopened.list_confirmed()
    assert len(confirmed) == 1
    assert confirmed[0]["full_name"] == "محمد أحمد علي"
    assert reopened.active_draft("s1") is None


def test_second_registration_gets_the_next_id(tmp_path):
    store = RegistrationStore(db_path=str(tmp_path / "reg2.db"))
    for session in ("a", "b"):
        store.start(session, channel="widget", external_user_id=session)
        store.step(session, "اسم المزارع")
        store.step(session, "01012345678")
        store.step(session, "المنيا")
        store.step(session, "3")
        store.step(session, "قمح")
        store.step(session, "تأكيد")
    ids = [record["registration_id"] for record in store.list_confirmed()]
    assert ids == ["BIO-1002", "BIO-1001"]


def test_cancel_removes_the_draft(tmp_path):
    store = RegistrationStore(db_path=str(tmp_path / "reg3.db"))
    store.start("c", channel="widget", external_user_id="c")
    result = store.step("c", "إلغاء")
    assert result["cancelled"] is True
    assert store.active_draft("c") is None
    assert store.list_confirmed() == []


def test_area_validation(tmp_path):
    store = RegistrationStore(db_path=str(tmp_path / "reg4.db"))
    store.start("d", channel="widget", external_user_id="d")
    store.step("d", "اسم المزارع")
    store.step("d", "01012345678")
    store.step("d", "سوهاج")
    assert "رقم بالفدان" in store.step("d", "كبير")["reply"]
    assert "منطقية" in store.step("d", "-4")["reply"]


def test_full_registration_in_german(tmp_path):
    """A German visitor walks the whole flow without a single Arabic sentence."""
    store = RegistrationStore(db_path=str(tmp_path / "reg_de.db"))
    started = store.start("de1", channel="widget", external_user_id="de1", language="de")
    assert "Anmeldung beim Verband" in started["reply"]

    assert "Handynummer" in store.step("de1", "Mohamed Ramadan Ali", language="de")["reply"]
    assert "Gouvernement" in store.step("de1", "01012345678", language="de")["reply"]
    assert "Fläche" in store.step("de1", "Gizeh", language="de")["reply"]
    # A German decimal comma is a number, not a rejected answer.
    assert "Kulturen" in store.step("de1", "2,5", language="de")["reply"]

    summary = store.step("de1", "Tomaten und Mais", language="de")
    assert "Ihre Anmeldung" in summary["reply"]
    assert "2.5 Feddan" in summary["reply"]

    done = store.step("de1", "bestätigen", language="de")
    assert done["done"] is True
    assert "Anmeldung gespeichert" in done["reply"]
    assert done["registration"]["registration_id"] == "BIO-1001"
    assert done["registration"]["phone"] == "+201012345678"
    assert done["registration"]["current_crops"] == "Tomaten und Mais"
