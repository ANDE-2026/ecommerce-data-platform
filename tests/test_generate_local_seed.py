from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
import tempfile
import unittest

from scripts.generate_local_seed import generate_dataset, main, render_sql, sql_literal


TZ_ICT = timezone(timedelta(hours=7))
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class TestGenerateLocalSeed(unittest.TestCase):
    def test_determinism(self) -> None:
        ds1 = generate_dataset(seed=2026)
        ds2 = generate_dataset(seed=2026)
        self.assertEqual(ds1, ds2)
        self.assertEqual(render_sql(ds1, seed=2026), render_sql(ds2, seed=2026))

    def test_counts_and_id_formats(self) -> None:
        ds = generate_dataset(seed=2026)
        self.assertEqual(
            set(ds.keys()),
            {"categories", "customers", "products", "orders", "order_items", "payments"},
        )

        categories = ds["categories"]
        customers = ds["customers"]
        products = ds["products"]
        orders = ds["orders"]
        order_items = ds["order_items"]
        payments = ds["payments"]

        self.assertEqual(len(categories), 12)
        root_cats = [c for c in categories if c["parent_category_id"] is None]
        child_cats = [c for c in categories if c["parent_category_id"] is not None]
        self.assertEqual(len(root_cats), 4)
        self.assertEqual(len(child_cats), 8)
        cat_ids = {c["category_id"] for c in categories}
        for c in child_cats:
            self.assertIn(c["parent_category_id"], cat_ids)
            self.assertNotEqual(c["parent_category_id"], c["category_id"])

        self.assertEqual(len(customers), 50)
        self.assertEqual(len(products), 36)
        self.assertEqual(len(orders), 200)
        self.assertGreaterEqual(len(order_items), 400)
        self.assertGreaterEqual(len(payments), 220)

        for c in categories:
            self.assertRegex(c["category_id"], r"^CAT\d{3}$")
        for c in customers:
            self.assertRegex(c["customer_id"], r"^CUS\d{6}$")
        for p in products:
            self.assertRegex(p["product_id"], r"^PRD\d{6}$")
        for o in orders:
            self.assertRegex(o["order_id"], r"^ORD\d{6}$")
        for i in order_items:
            self.assertRegex(i["order_item_id"], r"^ITM\d{8}$")
        for pay in payments:
            self.assertRegex(pay["payment_id"], r"^PAY\d{6}$")

    def test_uniqueness_and_enums(self) -> None:
        ds = generate_dataset(seed=2026)

        cat_names = [c["category_name"] for c in ds["categories"]]
        self.assertEqual(len(cat_names), len(set(cat_names)))

        emails = [c["email"] for c in ds["customers"]]
        self.assertEqual(len(emails), len(set(emails)))
        for email in emails:
            self.assertRegex(email, EMAIL_REGEX)

        for c in ds["customers"]:
            self.assertIn(c["status"], {"active", "inactive"})
            self.assertIn(c["customer_segment"], {"standard", "vip", "enterprise"})

        skus = [p["sku"] for p in ds["products"]]
        self.assertEqual(len(skus), len(set(skus)))
        for p in ds["products"]:
            self.assertIn(p["status"], {"active", "inactive", "discontinued"})
            self.assertGreater(p["cost_price"], Decimal("0.00"))
            self.assertGreaterEqual(p["unit_price"], p["cost_price"])

        order_product_pairs = [(i["order_id"], i["product_id"]) for i in ds["order_items"]]
        self.assertEqual(len(order_product_pairs), len(set(order_product_pairs)))

        for o in ds["orders"]:
            self.assertIn(
                o["order_status"],
                {"pending", "confirmed", "shipped", "completed", "cancelled"},
            )
            self.assertIn(o["channel"], {"web", "mobile_app", "social"})

        tx_refs = [p["transaction_ref"] for p in ds["payments"]]
        self.assertEqual(len(tx_refs), len(set(tx_refs)))
        for p in ds["payments"]:
            self.assertIn(p["payment_status"], {"pending", "success", "failed", "refunded"})
            self.assertIn(
                p["payment_method"], {"cash", "bank_transfer", "card", "e_wallet"}
            )

    def test_arithmetic_and_temporal_invariants(self) -> None:
        ds = generate_dataset(seed=2026)
        customers_by_id = {c["customer_id"]: c for c in ds["customers"]}
        orders_by_id = {o["order_id"]: o for o in ds["orders"]}

        items_by_order: dict[str, list[dict]] = {oid: [] for oid in orders_by_id}
        for item in ds["order_items"]:
            self.assertGreater(item["quantity"], 0)
            expected_gross = (item["unit_price"] * item["quantity"]).quantize(
                Decimal("0.01")
            )
            self.assertEqual(item["gross_amount"], expected_gross)
            self.assertGreaterEqual(item["discount_amount"], Decimal("0.00"))
            self.assertLessEqual(item["discount_amount"], item["gross_amount"])
            self.assertEqual(
                item["net_amount"], item["gross_amount"] - item["discount_amount"]
            )
            items_by_order[item["order_id"]].append(item)

        for oid, order in orders_by_id.items():
            items = items_by_order[oid]
            self.assertGreater(len(items), 0)
            self.assertEqual(order["gross_amount"], sum(i["gross_amount"] for i in items))
            self.assertEqual(
                order["discount_amount"], sum(i["discount_amount"] for i in items)
            )
            self.assertEqual(order["net_amount"], sum(i["net_amount"] for i in items))
            self.assertEqual(
                order["net_amount"], order["gross_amount"] - order["discount_amount"]
            )

            cust = customers_by_id[order["customer_id"]]
            self.assertGreaterEqual(order["order_date"], cust["registered_at"])

        for pay in ds["payments"]:
            order = orders_by_id[pay["order_id"]]
            self.assertGreaterEqual(pay["payment_date"], order["order_date"])
            self.assertGreaterEqual(pay["amount"], Decimal("0.00"))

    def test_kpi_coverage(self) -> None:
        ds = generate_dataset(seed=2026)

        completed_months = {
            o["order_date"].astimezone(TZ_ICT).strftime("%Y-%m")
            for o in ds["orders"]
            if o["order_status"] == "completed"
        }
        self.assertEqual(
            completed_months,
            {"2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"},
        )

        self.assertEqual(
            {o["order_status"] for o in ds["orders"]},
            {"pending", "confirmed", "shipped", "completed", "cancelled"},
        )
        self.assertEqual(
            {o["channel"] for o in ds["orders"]},
            {"web", "mobile_app", "social"},
        )
        self.assertEqual(
            {p["payment_status"] for p in ds["payments"]},
            {"pending", "success", "failed", "refunded"},
        )
        self.assertEqual(
            {p["payment_method"] for p in ds["payments"]},
            {"cash", "bank_transfer", "card", "e_wallet"},
        )
        self.assertEqual(
            {c["customer_segment"] for c in ds["customers"]},
            {"standard", "vip", "enterprise"},
        )
        self.assertEqual(
            {c["status"] for c in ds["customers"]},
            {"active", "inactive"},
        )

        customer_months: dict[str, set[str]] = {}
        for o in ds["orders"]:
            ym = o["order_date"].astimezone(TZ_ICT).strftime("%Y-%m")
            customer_months.setdefault(o["customer_id"], set()).add(ym)
        cohort_repeat_customers = [
            cid for cid, months in customer_months.items() if len(months) >= 2
        ]
        self.assertGreaterEqual(len(cohort_repeat_customers), 10)

        payments_by_order: dict[str, list[dict]] = {}
        for p in ds["payments"]:
            payments_by_order.setdefault(p["order_id"], []).append(p)

        retry_orders = 0
        for oid, pays in payments_by_order.items():
            ordered_pays = sorted(pays, key=lambda x: x["payment_date"])
            saw_failed = False
            for p in ordered_pays:
                if p["payment_status"] == "failed":
                    saw_failed = True
                elif p["payment_status"] == "success" and saw_failed:
                    retry_orders += 1
                    break
        self.assertGreaterEqual(retry_orders, 15)

    def test_sql_literal_escaping_and_idempotent_render(self) -> None:
        self.assertEqual(sql_literal(None), "NULL")
        self.assertEqual(sql_literal(True), "TRUE")
        self.assertEqual(sql_literal(False), "FALSE")
        self.assertEqual(sql_literal(42), "42")
        self.assertEqual(sql_literal(Decimal("12345.67")), "12345.67")
        dt = datetime(2026, 3, 15, 9, 30, 0, tzinfo=TZ_ICT)
        self.assertEqual(sql_literal(dt), "'2026-03-15T09:30:00+07:00'")
        self.assertEqual(sql_literal("O'Reilly"), "'O''Reilly'")

        ds = generate_dataset(seed=2026)
        sql = render_sql(ds, seed=2026)
        self.assertTrue(sql.startswith("BEGIN;"))
        self.assertIn(
            "TRUNCATE TABLE core.payments, core.order_items, core.orders, "
            "core.products, core.customers, core.categories CASCADE;",
            sql,
        )
        self.assertTrue(sql.rstrip().endswith("COMMIT;"))
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "seed.sql"
            rc = main(
                [
                    "--seed",
                    "2026",
                    "--customers",
                    "50",
                    "--products",
                    "36",
                    "--orders",
                    "200",
                    "--output",
                    str(out_path),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out_path.read_text(encoding="utf-8"), sql + "\n")

    def test_large_scale_generation(self) -> None:
        ds = generate_dataset(
            seed=2026, num_customers=1000, num_products=10500, num_orders=5000
        )
        self.assertEqual(len(ds["categories"]), 12)
        self.assertEqual(len(ds["customers"]), 1000)
        self.assertEqual(len(ds["products"]), 10500)
        self.assertEqual(len(ds["orders"]), 5000)
        self.assertGreaterEqual(len(ds["order_items"]), 10000)
        self.assertGreaterEqual(len(ds["payments"]), 5500)

        self.assertEqual(len({c["email"] for c in ds["customers"]}), 1000)
        self.assertEqual(len({p["sku"] for p in ds["products"]}), 10500)
        self.assertEqual(len({p["product_id"] for p in ds["products"]}), 10500)
        self.assertEqual(
            len({(i["order_id"], i["product_id"]) for i in ds["order_items"]}),
            len(ds["order_items"]),
        )
        self.assertEqual(
            len({p["transaction_ref"] for p in ds["payments"]}),
            len(ds["payments"]),
        )
        self.assertRegex(ds["products"][-1]["product_id"], r"^PRD\d{6}$")
        self.assertRegex(ds["orders"][-1]["order_id"], r"^ORD\d{6}$")
        self.assertRegex(ds["order_items"][-1]["order_item_id"], r"^ITM\d{8}$")
        self.assertRegex(ds["payments"][-1]["payment_id"], r"^PAY\d{6}$")

        orders_by_id = {o["order_id"]: o for o in ds["orders"]}
        for pay in ds["payments"]:
            self.assertGreaterEqual(
                pay["payment_date"], orders_by_id[pay["order_id"]]["order_date"]
            )


if __name__ == "__main__":
    unittest.main()
