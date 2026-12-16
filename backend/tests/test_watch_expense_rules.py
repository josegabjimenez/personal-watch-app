"""Synthetic expense classification and recovery. No external services."""
import copy
import unittest
from unittest.mock import Mock

from test_mobile_expense_capture import (
    CATALOG, HISTORY_ALMUERZO, FakeGateway, confirmed_payload, expense, payload,
)


class WatchExpenseRulesTests(unittest.TestCase):
    def setUp(self):
        self.catalog = copy.deepcopy(CATALOG)
        self.catalog["budgets"].append({"id": "21", "name": "Home"})
        self.gateway = FakeGateway()
        self.gateway.load_catalog = Mock(return_value=self.catalog)

    def preview(self, text):
        result = expense.process_payload(payload(text), self.gateway, dry_run=True)
        self.assertFalse(result["write_committed"])
        self.assertFalse(self.gateway.created)
        return result

    def test_merchant_is_not_purpose(self):
        for text in ("20 mil MercadoLibre", "20 mil mercado libre", "20 mil supermercado"):
            with self.subTest(text=text):
                result = self.preview(text)
                self.assertEqual(result["decision"], "needs_confirmation")
                self.assertEqual(result["question"].count("?"), 1)
                self.assertNotRegex(result["question"], "categoría|presupuesto")
        plan = self.preview("20 mil bombillo en Mercado Libre")["plan"]
        self.assertEqual((plan["category_name"], plan["budget_name"]), ("Home", "Home"))
        self.assertEqual(self.preview("20 mil verduras en supermercado")["plan"]["budget_name"], "Mercado")

    def test_context_beats_generic_food_and_transport(self):
        self.catalog["categories"].append({"id": "31", "name": "Amorcito"})
        self.catalog["budgets"].append({"id": "33", "name": "Social y Regalos"})
        self.assertEqual(self.preview("30 mil cena con mi pareja")["plan"]["budget_id"], "33")
        self.assertEqual(self.preview("30 mil Uber Eats")["plan"]["budget_id"], "12")
        self.assertEqual(self.preview("30 mil parqueadero")["plan"]["budget_id"], "3")
        self.assertEqual(self.preview("30 mil cena y gasolina")["error"], "mixed_purpose")

    def test_reusable_title_payment_source_and_existing_tags_only(self):
        self.catalog["tags"].append({"id": "42", "name": "Taxi"})
        self.gateway.history = [dict(HISTORY_ALMUERZO, description="Viaje en taxi",
                                     category_name="Transport", category_id="2", budget_id="3",
                                     budget_name="Transporte", destination_id="8", destination_name="Transport",
                                     tags=["Taxi", "Missing"], notes="stale")]
        plan = self.preview("31 mil taxi por Nequi")["plan"]
        self.assertEqual(plan["description"], "Viaje en taxi")
        self.assertEqual(plan["tags"], ["Taxi"])
        self.assertEqual(plan["source_name"], "Nequi")
        self.assertNotIn("notes", plan)

    def test_system_cash_never_substitutes_an_asset(self):
        self.catalog["accounts"].append({"id": "47", "type": "cash", "name": "Cash account"})
        self.gateway.history = [dict(HISTORY_ALMUERZO, description="Compra especial",
                                     destination_id="47", destination_name="Cash account")]
        plan = self.preview("30 mil compra especial en efectivo")["plan"]
        self.assertEqual((plan["source_id"], plan["destination_id"]), ("4", "47"))
        self.gateway.history[0].update(destination_id="4", destination_name="Cash")
        self.assertNotIn("plan", self.preview("30 mil compra especial en efectivo"))

    def test_pet_cannot_borrow_another_animals_template(self):
        self.catalog["categories"].append({"id": "99", "name": "Pet"})
        self.gateway.history = [dict(HISTORY_ALMUERZO, description="Veterinaria de Coco",
                                     category_id="99", category_name="Pet")]
        self.assertNotIn("plan", self.preview("32 mil veterinaria de Nube"))
        self.assertEqual(self.preview("32 mil veterinaria de Coco")["plan"]["category_name"], "Pet")

    def test_card_and_non_consumption_never_become_cash_expenses(self):
        for text in ("fp 20 mil taxi TC2", "voy a hacer la reserva 20 mil", "20 mil capital",
                     "20 mil reembolso de cena", "corrige 30 mil almuerzo", "20 mil ahorro",
                     "20 mil cena compartida", "20 mil abono", "30 mil cuota pendiente"):
            with self.subTest(text=text):
                self.assertNotIn("plan", self.preview(text))
        self.gateway.load_catalog.assert_not_called()

    def test_current_limit_required_preflight_and_commit(self):
        self.gateway.budget_available = Mock(return_value=False)
        self.assertEqual(self.preview("10 mil taxi")["error"], "budget_unavailable")
        self.gateway.budget_available.return_value = True
        body, _ = confirmed_payload("10 mil taxi", self.gateway)
        self.gateway.budget_available.return_value = False
        self.assertFalse(expense.process_payload(body, self.gateway, dry_run=False)["write_committed"])
        self.assertEqual(self.gateway.created, [])

    def test_duplicate_during_preview_or_after_confirmation(self):
        body, result = confirmed_payload("31 mil taxi", self.gateway)
        plan = result["plan"]
        row = dict(plan, type="withdrawal", amount="31000.00", external_id="other", journal_id="21")
        self.gateway.history = [row]
        self.assertEqual(self.preview("31 mil taxi")["error"], "possible_duplicate")
        self.assertFalse(expense.process_payload(body, self.gateway, dry_run=False)["write_committed"])
        self.assertFalse(self.gateway.created)
        self.assertIn("plan", self.preview("32 mil taxi"))
        self.assertIn("plan", self.preview("31 mil almuerzo"))

    def test_detail_readback_mismatch_never_reports_success(self):
        body, _ = confirmed_payload("31 mil taxi", self.gateway)
        self.gateway.read_journal = Mock(return_value={"type": "deposit"})
        result = expense.process_payload(body, self.gateway, dry_run=False)
        self.assertFalse(result["write_committed"])
        self.assertEqual(len(self.gateway.created), 1)
        self.gateway.read_journal.assert_called_with("8001", "9001")
        expense.process_payload(body, self.gateway, dry_run=False)
        self.assertEqual(len(self.gateway.created), 1)

    def test_exact_notes_and_cop_amount_do_not_confuse_reference_numbers(self):
        body, result = confirmed_payload("17,5 mil taxi notes: viaje 57", self.gateway)
        self.assertEqual(result["plan"]["amount_cop"], 17500)
        self.assertTrue(expense.process_payload(body, self.gateway, dry_run=False)["write_committed"])
        self.assertEqual(self.gateway.created[0]["notes"], "viaje 57")
        self.assertNotEqual(expense.compute_plan_hash(dict(result["plan"], notes="x")), result["plan_hash"])

    def test_relative_date_and_conflicting_date(self):
        day, error = expense.parse_transaction_date("ayer", "2026-03-01T04:30:00Z")
        self.assertEqual((day, error), ("2026-02-27", None))
        for text in ("20 mil ayer y hoy taxi", "20 mil mayo taxi", "20 mil taxi mañana"):
            self.assertNotIn("plan", self.preview(text))

    def test_previous_weekday_in_bogota(self):
        for instant, expected in (("2026-03-01T04:30:00Z", "2026-02-21"),
                                  ("2026-03-01T05:30:00Z", "2026-02-28")):
            self.assertEqual(expense.parse_transaction_date("el sábado pasado", instant), (expected, None))
        plan = self.preview("20 mil taxi el sábado pasado")["plan"]
        self.assertEqual((plan["description"], plan["date"]), ("Taxi", "2026-08-29"))
        self.assertNotIn("plan", self.preview("20 mil taxi ayer y el sábado pasado"))

    def test_subscription_checks_history_and_recurring_link(self):
        self.assertEqual(expense.extract_concept("25 mil Demo+"), "Demo +")
        self.assertEqual(expense.extract_concept("25 mil Demo plus"), "Demo +")
        self.assertNotIn("plan", self.preview("25 mil Demo Plus"))
        self.gateway.history = [dict(HISTORY_ALMUERZO, description="Demo +", date="2026-07-24",
            amount="25000", category_name="Subscriptions", category_id="5", budget_id="5",
            budget_name="Suscripciones y Herramientas", destination_id="11", destination_name="Subscriptions",
            recurrence_id="4")]
        plan = self.preview("25 mil Demo Plus")["plan"]
        self.assertEqual((plan["description"], plan["source_id"]), ("Demo +", "4"))
        self.assertEqual(self.preview("25 mil Demo + por Nequi")["plan"]["source_id"], "6")
        self.gateway.history.append(dict(self.gateway.history[0], journal_id="702", source_id="6"))
        self.assertEqual(self.preview("25 mil Demo Plus")["error"], "ambiguous_account")
        self.gateway.history.pop()
        self.gateway.history[0]["date"] = "2026-08-24"
        self.assertEqual(self.preview("25 mil Demo Plus")["error"], "possible_duplicate")

    def test_queries_cards_and_price_changes_do_not_offer_new_expenses(self):
        for text in ("no registres 20 mil taxi", "¿gasté 20 mil en taxi?",
                     "20 mil taxi TC dos", "20 mil taxi TC4", "20 mil taxi T C tres",
                     "actualiza Netflix a 20 mil", "corrigí 30 mil taxi", "aumentó Netflix a 20 mil",
                     "20 mil recargo de Netflix", "25 mil taxi hace una semana",
                     "20 mil taxi mes próximo", "20 mil taxi ayer, hoy", "20 mil taxi anoche"):
            with self.subTest(text=text):
                self.assertNotIn("plan", self.preview(text))
        self.gateway.load_catalog.assert_not_called()

    def test_monthly_service_links_and_price_changes_require_review(self):
        body, result = confirmed_payload("25 mil Netflix", self.gateway)
        plan = result["plan"]
        row = dict(plan, type="withdrawal", date="2026-08-04", amount="25000",
                   external_id="different", journal_id="42")
        for link in ("subscription_id", "bill_id", "recurrence_id"):
            for changed in ({}, {"amount": "21000"}, {"amount": "21000", "source_id": "6"}):
                with self.subTest(link=link, changed=changed):
                    self.gateway.history = [{**row, link: "5", **changed}]
                    self.assertEqual(self.preview("25 mil Netflix")["error"], "possible_duplicate")
                    self.assertFalse(expense.process_payload(body, self.gateway, dry_run=False)["write_committed"])
                    self.assertFalse(self.gateway.created)
        self.gateway.history = [row]
        self.assertEqual(self.preview("25 mil Netflix")["error"], "possible_duplicate")
        self.assertIn("plan", self.preview("25 mil Spotify"))
        self.gateway.history = [dict(row, subscription_id="5", date="2026-07-04")]
        self.assertIn("plan", self.preview("25 mil Netflix"))

    def test_service_tier_and_other_repeat_purchases_are_distinct(self):
        plan = self.preview("25 mil Netflix")["plan"]
        row = dict(plan, type="withdrawal", date="2026-08-04", amount="25000",
                   external_id="other", journal_id="42", subscription_id="5", description="Netflix +")
        self.assertFalse(expense.possible_duplicate(plan, [row]))
        taxi = self.preview("25 mil taxi")["plan"]
        ride = dict(taxi, type="withdrawal", date="2026-08-04", amount="25000")
        self.assertFalse(expense.possible_duplicate(taxi, [ride]))
        self.assertTrue(expense.possible_duplicate(taxi, [dict(ride, subscription_id="5")]))

    def test_ambiguous_merchant_never_silently_changes_the_payment_account(self):
        for text in ("25 mil taxi en Nike", "25 mil taxi con Nicky", "25 mil taxi por Nike"):
            with self.subTest(text=text):
                self.assertEqual(self.preview(text)["error"], "ambiguous_account")
        self.assertEqual(self.preview("25 mil taxi en Nequi")["plan"]["source_id"], "6")

    def test_unbudgeted_transport_preserves_template_and_checks_current_limit(self):
        self.catalog["accounts"].append({"id": "61", "type": "cash", "name": "Cash account"})
        self.catalog["tags"].append({"id": "70", "name": "Demo"})
        for title in ("Taxi", "Parqueadero"):
            row = dict(HISTORY_ALMUERZO, description=title, category_id="2", category_name="Transport",
                       destination_id="61", destination_name="Cash account", tags=["Demo"],
                       budget_id=None, budget_name=None, date="2026-07-10")
            self.gateway.history = [row]
            plan = self.preview("21 mil " + title + " por Nequi")["plan"]
            self.assertEqual((plan["budget_id"], plan["description"], plan["destination_id"],
                              plan["source_id"], plan["tags"]), ("3", title, "61", "6", ["Demo"]))
            self.assertIsNone(row["budget_id"])
        body, _ = confirmed_payload("21 mil parqueadero", self.gateway)
        self.gateway.budget_available = Mock(return_value=False)
        self.assertEqual(self.preview("21 mil parqueadero")["error"], "budget_unavailable")
        self.assertFalse(expense.process_payload(body, self.gateway, dry_run=False)["write_committed"])
        self.assertFalse(self.gateway.created)

    def test_missing_budget_does_not_replace_stale_or_conflicting_data(self):
        row = dict(HISTORY_ALMUERZO, description="Taxi", category_id="2", category_name="Transport",
                   destination_id="8", destination_name="Transport", budget_id=None, budget_name=None)
        for change in ({"budget_id": "999"}, {"budget_name": "Retired"},
                       {"category_id": "1", "category_name": "Food"}, {"destination_id": "999"}):
            self.gateway.history = [dict(row, **change)]
            self.assertNotIn("plan", self.preview("21 mil taxi"))
        self.gateway.history = [row, dict(row, budget_id="8", budget_name="Buffer Imprevistos")]
        self.assertEqual(self.preview("21 mil taxi")["error"], "ambiguous_history")
        self.gateway.history = [row]
        self.catalog["budgets"].append({"id": "888", "name": "Transporte", "active": True})
        self.assertNotIn("plan", self.preview("21 mil taxi"))

    def test_ambiguous_templates_do_not_force_defaults(self):
        self.gateway.history = [HISTORY_ALMUERZO, dict(HISTORY_ALMUERZO, budget_id="8")]
        result = self.preview("42 mil almuerzo")
        self.assertEqual(result["error"], "ambiguous_history")
        self.assertNotRegex(result["question"], "categoría|presupuesto")

    def test_pagination_and_detail_contract(self):
        gateway = object.__new__(expense.FireflyGateway)
        first = {"data": [{"id": "4", "attributes": {}}], "meta": {"pagination": {"total_pages": 2}}}
        last = {"data": [{"id": "9", "attributes": {}}], "meta": {"pagination": {"total_pages": 2}}}
        gateway._request = Mock(side_effect=[first, last])
        self.assertEqual(len(list(gateway._pages("/api/v1/categories"))), 2)
        gateway._request = Mock(side_effect=[first, first])
        with self.assertRaises(expense.FireflyError):
            list(gateway._pages("/api/v1/categories"))
        gateway._request = Mock(return_value={"data": {"id": "1", "attributes": {
            "transactions": [{"transaction_journal_id": "2"}]}}})
        self.assertEqual(gateway.read_journal("1", "2")["group_id"], "1")
        with self.assertRaises(expense.FireflyError):
            gateway.read_journal("1", "3")
