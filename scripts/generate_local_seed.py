#!/usr/bin/env python3
"""Deterministic local test seed data generator for core.* PostgreSQL tables."""

from __future__ import annotations

import argparse
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import random
from typing import Any

TZ_ICT = timezone(timedelta(hours=7))
DEFAULT_OUTPUT = Path("sql/local_test/seed_data.sql")

CITIES = ("Ho Chi Minh", "Ha Noi", "Da Nang", "Can Tho", "Hai Phong")
CUSTOMER_SEGMENTS = ("standard", "vip", "enterprise")
CUSTOMER_STATUSES = ("active", "inactive")
PRODUCT_STATUSES = ("active", "inactive", "discontinued")
ORDER_STATUSES = ("pending", "confirmed", "shipped", "completed", "cancelled")
CHANNELS = ("web", "mobile_app", "social")
PAYMENT_METHODS = ("cash", "bank_transfer", "card", "e_wallet")

CATEGORY_SPECS: list[tuple[str, str, str | None, str]] = [
    ("CAT001", "Electronics", None, "Consumer electronics and digital devices"),
    ("CAT002", "Fashion", None, "Apparel, footwear, and everyday accessories"),
    ("CAT003", "Home & Living", None, "Household appliances, furniture, and decor"),
    ("CAT004", "Beauty & Health", None, "Skincare, cosmetics, and personal wellness"),
    ("CAT005", "Smartphones & Tablets", "CAT001", "Mobile phones, tablets, and chargers"),
    ("CAT006", "Laptops & Accessories", "CAT001", "Notebooks, keyboards, mice, and hubs"),
    ("CAT007", "Men's Apparel", "CAT002", "Men's shirts, trousers, and outerwear"),
    ("CAT008", "Women's Apparel", "CAT002", "Women's dresses, tops, and activewear"),
    ("CAT009", "Kitchen & Dining", "CAT003", "Cookware, air fryers, and tableware"),
    ("CAT010", "Furniture & Decor", "CAT003", "Desks, ergonomic chairs, and lighting"),
    ("CAT011", "Skincare & Cosmetics", "CAT004", "Cleansers, serums, and sunscreens"),
    ("CAT012", "Personal Care & Wellness", "CAT004", "Supplements, oral care, and grooming"),
]

# 36 products distributed across the 8 child categories (CAT005..CAT012)
PRODUCT_SPECS: list[tuple[str, str, int, int]] = [
    ("Samsung Galaxy A55 5G 128GB", "CAT005", 8990000, 6800000),
    ("Apple iPhone 15 128GB", "CAT005", 19490000, 16200000),
    ("Xiaomi Redmi Note 13 Pro", "CAT005", 6490000, 4900000),
    ("iPad Air M2 11-inch WiFi", "CAT005", 16490000, 13800000),
    ("Anker 65W GaN Fast Charger", "CAT005", 690000, 410000),
    ("Logitech MX Master 3S Mouse", "CAT006", 2290000, 1650000),
    ("Keychron K2 Pro Mechanical Keyboard", "CAT006", 2490000, 1750000),
    ("Dell Inspiron 15 i5 16GB Laptop", "CAT006", 15990000, 13100000),
    ("UGREEN USB-C 7-in-1 Hub", "CAT006", 750000, 450000),
    ("Sony WH-1000XM5 Headphones", "CAT006", 7490000, 5600000),
    ("Men's Linen Oxford Shirt", "CAT007", 450000, 220000),
    ("Men's Slim Chino Trousers", "CAT007", 590000, 310000),
    ("Men's Cotton Pique Polo", "CAT007", 350000, 175000),
    ("Men's Lightweight Windbreaker", "CAT007", 790000, 430000),
    ("Women's Midi Linen Dress", "CAT008", 680000, 340000),
    ("Women's High-Waist Wide Jeans", "CAT008", 620000, 320000),
    ("Women's UV Protection Jacket", "CAT008", 490000, 250000),
    ("Women's Ribbed Knit Cardigan", "CAT008", 540000, 280000),
    ("Philips 6.2L Digital Air Fryer", "CAT009", 2890000, 2050000),
    ("LocknLock Glass Food Container Set", "CAT009", 490000, 270000),
    ("Panasonic Rice Cooker 1.8L", "CAT009", 1850000, 1320000),
    ("Elmich Non-Stick Skillet 28cm", "CAT009", 560000, 320000),
    ("Kangaroo Electric Kettle 1.7L", "CAT009", 420000, 240000),
    ("Ergonomic Mesh Office Chair", "CAT010", 3290000, 2250000),
    ("Minimalist Oak Study Desk", "CAT010", 2490000, 1650000),
    ("Xiaomi Smart LED Desk Lamp", "CAT010", 690000, 430000),
    ("Linen Throw Pillow Set (2 pcs)", "CAT010", 320000, 160000),
    ("La Roche-Posay Anthelios SPF50+", "CAT011", 465000, 290000),
    ("CeraVe Foaming Facial Cleanser", "CAT011", 395000, 245000),
    ("The Ordinary Niacinamide 10% Serum", "CAT011", 260000, 155000),
    ("Bioderma Sensibio H2O 500ml", "CAT011", 435000, 275000),
    ("L'Oreal Revitalift Hyaluronic Cream", "CAT011", 495000, 310000),
    ("Oral-B Vitality Electric Toothbrush", "CAT012", 790000, 490000),
    ("Blackmores Fish Oil 1000mg", "CAT012", 520000, 330000),
    ("Philips Norelco Beard Trimmer", "CAT012", 950000, 610000),
    ("Lifebuoy Antibacterial Body Wash 800g", "CAT012", 185000, 105000),
]

LAST_NAMES = (
    "Nguyen",
    "Tran",
    "Le",
    "Pham",
    "Hoang",
    "Huynh",
    "Phan",
    "Vu",
    "Vo",
    "Dang",
    "Bui",
    "Do",
    "Ho",
    "Ngo",
    "Duong",
)

MIDDLE_NAMES = ("Van", "Thi", "Minh", "Quoc", "Ngoc", "Anh", "Duc", "Thanh", "Gia", "Khanh")

FIRST_NAMES = (
    "An",
    "Binh",
    "Chi",
    "Dung",
    "Hanh",
    "Hieu",
    "Hoa",
    "Hung",
    "Huy",
    "Khang",
    "Lan",
    "Linh",
    "Long",
    "Mai",
    "Nam",
    "Nga",
    "Nhi",
    "Phong",
    "Phuc",
    "Phuong",
    "Quan",
    "Quynh",
    "Son",
    "Tam",
    "Thao",
    "Thinh",
    "Thu",
    "Trang",
    "Tuan",
    "Vy",
)

EMAIL_DOMAINS = ("gmail.com", "outlook.com", "yahoo.com", "vnmail.vn")
STREETS = (
    "Nguyen Hue",
    "Le Loi",
    "Tran Hung Dao",
    "Hai Ba Trung",
    "Vo Van Tan",
    "Cau Giay",
    "Nguyen Van Linh",
    "Bach Dang",
    "30 Thang 4",
    "Lach Tray",
)
DISTRICTS = (
    "District 1",
    "District 3",
    "District 7",
    "Hoan Kiem",
    "Ba Dinh",
    "Hai Chau",
    "Ninh Kieu",
    "Ngo Quyen",
)

TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "categories": (
        "category_id",
        "category_name",
        "parent_category_id",
        "description",
        "is_active",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
    "customers": (
        "customer_id",
        "full_name",
        "email",
        "phone",
        "customer_segment",
        "city",
        "country",
        "status",
        "registered_at",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
    "products": (
        "product_id",
        "sku",
        "product_name",
        "category_id",
        "unit_price",
        "cost_price",
        "status",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
    "orders": (
        "order_id",
        "customer_id",
        "order_date",
        "order_status",
        "channel",
        "gross_amount",
        "discount_amount",
        "net_amount",
        "currency",
        "shipping_address",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
    "order_items": (
        "order_item_id",
        "order_id",
        "product_id",
        "quantity",
        "unit_price",
        "gross_amount",
        "discount_amount",
        "net_amount",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
    "payments": (
        "payment_id",
        "order_id",
        "payment_date",
        "payment_method",
        "payment_status",
        "amount",
        "currency",
        "transaction_ref",
        "source_system",
        "ingested_at",
        "created_at",
        "updated_at",
    ),
}


def _quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _random_timestamp(rng: random.Random, start: datetime, end: datetime) -> datetime:
    total_seconds = int((end - start).total_seconds())
    if total_seconds <= 0:
        return start
    return start + timedelta(seconds=rng.randint(0, total_seconds))


def _build_categories() -> list[dict[str, Any]]:
    base_ts = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ_ICT)
    rows: list[dict[str, Any]] = []
    for cat_id, name, parent_id, desc in CATEGORY_SPECS:
        rows.append(
            {
                "category_id": cat_id,
                "category_name": name,
                "parent_category_id": parent_id,
                "description": desc,
                "is_active": True,
                "source_system": "oltp",
                "ingested_at": base_ts,
                "created_at": base_ts,
                "updated_at": base_ts,
            }
        )
    return rows


VARIANT_COLORS = (
    "Black",
    "White",
    "Silver",
    "Navy",
    "Gray",
    "Beige",
    "Green",
    "Blue",
    "Red",
    "Gold",
)
VARIANT_EDITIONS = (
    "Standard",
    "Pro",
    "Plus",
    "Lite",
    "Max",
    "Essential",
    "Classic",
    "Limited",
    "2026 Edition",
    "Compact",
)

def _build_products(rng: random.Random, num_products: int = 36) -> list[dict[str, Any]]:
    base_ts = datetime(2026, 1, 1, 8, 30, 0, tzinfo=TZ_ICT)
    statuses = _allocate_values(rng, num_products, PRODUCT_STATUSES, (0.85, 0.08, 0.07))
    sku_width = max(4, len(str(num_products)))

    rows: list[dict[str, Any]] = []
    for idx in range(1, num_products + 1):
        if idx <= len(PRODUCT_SPECS):
            name, cat_id, unit_vnd, cost_vnd = PRODUCT_SPECS[idx - 1]
        else:
            base_name, cat_id, base_unit, base_cost = PRODUCT_SPECS[
                (idx - 1) % len(PRODUCT_SPECS)
            ]
            color = VARIANT_COLORS[(idx // len(PRODUCT_SPECS)) % len(VARIANT_COLORS)]
            edition = VARIANT_EDITIONS[
                (idx // (len(PRODUCT_SPECS) * len(VARIANT_COLORS))) % len(VARIANT_EDITIONS)
            ]
            name = f"{base_name} - {edition} {color} #{idx}"
            factor = rng.uniform(0.85, 1.25)
            unit_vnd = max(50000, int(round((base_unit * factor) / 1000.0)) * 1000)
            margin_ratio = rng.uniform(0.55, 0.80)
            cost_vnd = max(20000, int(round((unit_vnd * margin_ratio) / 1000.0)) * 1000)
            if cost_vnd > unit_vnd:
                cost_vnd = unit_vnd

        created = base_ts + timedelta(seconds=idx * 30)
        rows.append(
            {
                "product_id": f"PRD{idx:06d}",
                "sku": f"SKU-{idx:0{sku_width}d}",
                "product_name": name,
                "category_id": cat_id,
                "unit_price": Decimal(f"{unit_vnd}.00"),
                "cost_price": Decimal(f"{cost_vnd}.00"),
                "status": statuses[idx - 1],
                "source_system": "oltp",
                "ingested_at": created,
                "created_at": created,
                "updated_at": created,
            }
        )
    return rows


def _build_customers(rng: random.Random, num_customers: int) -> list[dict[str, Any]]:
    # Ensure at least 40% of customers register in early January so multi-month cohorts are rich.
    early_cutoff = max(12, int(num_customers * 0.4))
    jan_start = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ_ICT)
    jan_early_end = datetime(2026, 1, 20, 20, 0, 0, tzinfo=TZ_ICT)
    reg_end = datetime(2026, 6, 15, 22, 0, 0, tzinfo=TZ_ICT)

    segments = _allocate_values(rng, num_customers, CUSTOMER_SEGMENTS, (0.68, 0.22, 0.10))
    statuses = _allocate_values(rng, num_customers, CUSTOMER_STATUSES, (0.88, 0.12))

    rows: list[dict[str, Any]] = []
    for idx in range(1, num_customers + 1):
        last = rng.choice(LAST_NAMES)
        middle = rng.choice(MIDDLE_NAMES)
        first = rng.choice(FIRST_NAMES)
        full_name = f"{last} {middle} {first}"
        slug = f"{first.lower()}.{last.lower()}.{idx:03d}"
        domain = rng.choice(EMAIL_DOMAINS)
        phone_prefix = rng.choice(("090", "091", "093", "097", "098", "086"))
        phone = f"{phone_prefix}{rng.randint(1000000, 9999999):07d}"

        if idx <= early_cutoff:
            registered_at = _random_timestamp(rng, jan_start, jan_early_end)
        else:
            registered_at = _random_timestamp(rng, jan_early_end + timedelta(hours=1), reg_end)

        rows.append(
            {
                "customer_id": f"CUS{idx:06d}",
                "full_name": full_name,
                "email": f"{slug}@{domain}",
                "phone": phone,
                "customer_segment": segments[idx - 1],
                "city": CITIES[(idx - 1) % len(CITIES)],
                "country": "Vietnam",
                "status": statuses[idx - 1],
                "registered_at": registered_at,
                "source_system": "oltp",
                "ingested_at": registered_at,
                "created_at": registered_at,
                "updated_at": registered_at,
            }
        )
    return rows


def _allocate_values(
    rng: random.Random,
    count: int,
    choices: tuple[str, ...],
    weights: tuple[float, ...],
) -> list[str]:
    """Build a list of length `count` guaranteeing every choice appears when count >= len(choices)."""
    if count <= len(choices):
        result = list(choices[:count])
        rng.shuffle(result)
        return result

    result = list(choices)
    remaining = count - len(choices)
    result.extend(rng.choices(choices, weights=weights, k=remaining))
    rng.shuffle(result)
    return result


def _month_bounds(month: int) -> tuple[datetime, datetime]:
    last_day = monthrange(2026, month)[1]
    start = datetime(2026, month, 1, 0, 0, 0, tzinfo=TZ_ICT)
    end = datetime(2026, month, last_day, 23, 59, 59, tzinfo=TZ_ICT)
    return start, end


def _build_orders_and_items(
    rng: random.Random,
    customers: list[dict[str, Any]],
    products: list[dict[str, Any]],
    num_orders: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    statuses = _allocate_values(
        rng, num_orders, ORDER_STATUSES, (0.08, 0.12, 0.15, 0.53, 0.12)
    )
    channels = _allocate_values(rng, num_orders, CHANNELS, (0.45, 0.40, 0.15))

    # Guarantee every month 1..6 receives orders and at least one completed order.
    months = [(i % 6) + 1 for i in range(num_orders)]
    rng.shuffle(months)
    if num_orders >= 6:
        completed_indices = [i for i, st in enumerate(statuses) if st == "completed"]
        seen_months = {months[i] for i in completed_indices}
        missing_months = [m for m in range(1, 7) if m not in seen_months]
        for m in missing_months:
            for idx, st in enumerate(statuses):
                if st == "completed" and months.count(months[idx]) > 1:
                    months[idx] = m
                    break

    orders: list[dict[str, Any]] = []
    order_items: list[dict[str, Any]] = []
    item_counter = 1
    discount_rates = (
        Decimal("0.00"),
        Decimal("0.00"),
        Decimal("0.05"),
        Decimal("0.10"),
        Decimal("0.15"),
    )

    eligible_by_month: dict[int, list[dict[str, Any]]] = {}
    earliest_customer = min(customers, key=lambda c: c["registered_at"])
    for m in range(1, 7):
        _, m_end = _month_bounds(m)
        eligible = [c for c in customers if c["registered_at"] <= m_end]
        eligible_by_month[m] = eligible if eligible else [earliest_customer]

    for idx in range(1, num_orders + 1):
        month = months[idx - 1]
        m_start, m_end = _month_bounds(month)
        customer = rng.choice(eligible_by_month[month])

        earliest = max(m_start, customer["registered_at"])
        order_date = _random_timestamp(rng, earliest, m_end)

        num_items = rng.choices((1, 2, 3, 4), weights=(10, 35, 35, 20), k=1)[0]
        chosen_products = rng.sample(products, k=min(num_items, len(products)))

        order_id = f"ORD{idx:06d}"
        order_gross = Decimal("0.00")
        order_discount = Decimal("0.00")
        order_net = Decimal("0.00")

        for prod in chosen_products:
            qty = rng.randint(1, 3)
            unit_price = prod["unit_price"]
            gross = _quantize_money(unit_price * qty)
            rate = rng.choice(discount_rates)
            discount = _quantize_money(gross * rate)
            if discount > gross:
                discount = gross
            net = gross - discount

            order_items.append(
                {
                    "order_item_id": f"ITM{item_counter:08d}",
                    "order_id": order_id,
                    "product_id": prod["product_id"],
                    "quantity": qty,
                    "unit_price": unit_price,
                    "gross_amount": gross,
                    "discount_amount": discount,
                    "net_amount": net,
                    "source_system": "oltp",
                    "ingested_at": order_date,
                    "created_at": order_date,
                    "updated_at": order_date,
                }
            )
            item_counter += 1
            order_gross += gross
            order_discount += discount
            order_net += net

        street_no = rng.randint(10, 499)
        address = (
            f"{street_no} {rng.choice(STREETS)}, {rng.choice(DISTRICTS)}, "
            f"{customer['city']}, Vietnam"
        )
        updated_at = order_date + timedelta(hours=rng.randint(1, 48))

        orders.append(
            {
                "order_id": order_id,
                "customer_id": customer["customer_id"],
                "order_date": order_date,
                "order_status": statuses[idx - 1],
                "channel": channels[idx - 1],
                "gross_amount": order_gross,
                "discount_amount": order_discount,
                "net_amount": order_net,
                "currency": "VND",
                "shipping_address": address,
                "source_system": "oltp",
                "ingested_at": order_date,
                "created_at": order_date,
                "updated_at": updated_at,
            }
        )

    return orders, order_items


def _build_payments(rng: random.Random, orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payments: list[dict[str, Any]] = []
    pay_idx = 1

    paid_orders = [
        o for o in orders if o["order_status"] in ("completed", "shipped", "confirmed")
    ]
    # Pick at least 18 orders (or all paid orders if fewer) to demonstrate failed -> success retry.
    retry_target = min(len(paid_orders), max(18, len(paid_orders) // 6))
    retry_order_ids = {o["order_id"] for o in rng.sample(paid_orders, k=retry_target)}

    def add_payment(
        order: dict[str, Any],
        p_date: datetime,
        method: str,
        status: str,
        amount: Decimal,
    ) -> None:
        nonlocal pay_idx
        tx_suffix = rng.randint(100000, 999999)
        payments.append(
            {
                "payment_id": f"PAY{pay_idx:06d}",
                "order_id": order["order_id"],
                "payment_date": p_date,
                "payment_method": method,
                "payment_status": status,
                "amount": amount,
                "currency": order["currency"],
                "transaction_ref": f"TXN-2026-{pay_idx:06d}-{tx_suffix}",
                "source_system": "oltp",
                "ingested_at": p_date,
                "created_at": p_date,
                "updated_at": p_date,
            }
        )
        pay_idx += 1

    cancelled_idx = 0
    pending_idx = 0

    for idx, order in enumerate(orders):
        o_status = order["order_status"]
        o_date = order["order_date"]
        amount = order["net_amount"]
        # Cycle through all 4 payment methods evenly then add randomness
        method = PAYMENT_METHODS[idx % len(PAYMENT_METHODS)]

        if o_status in ("completed", "shipped", "confirmed"):
            if order["order_id"] in retry_order_ids:
                fail_date = o_date + timedelta(minutes=rng.randint(2, 45))
                fail_method = rng.choice(("card", "e_wallet", "bank_transfer"))
                add_payment(order, fail_date, fail_method, "failed", amount)
                success_date = fail_date + timedelta(minutes=rng.randint(10, 180))
                add_payment(order, success_date, method, "success", amount)
            else:
                pay_date = o_date + timedelta(minutes=rng.randint(1, 120))
                add_payment(order, pay_date, method, "success", amount)
        elif o_status == "cancelled":
            if cancelled_idx % 3 == 0:
                pay_date = o_date + timedelta(minutes=rng.randint(5, 60))
                add_payment(order, pay_date, method, "failed", amount)
            elif cancelled_idx % 3 == 1:
                pay_date = o_date + timedelta(hours=rng.randint(2, 24))
                add_payment(order, pay_date, method, "refunded", amount)
            else:
                success_date = o_date + timedelta(minutes=rng.randint(5, 60))
                add_payment(order, success_date, method, "success", amount)
                refund_date = success_date + timedelta(hours=rng.randint(4, 48))
                add_payment(order, refund_date, method, "refunded", amount)
            cancelled_idx += 1
        else:  # pending
            if pending_idx % 4 == 0:
                fail_date = o_date + timedelta(minutes=rng.randint(5, 45))
                add_payment(order, fail_date, method, "failed", amount)
                pend_date = fail_date + timedelta(minutes=rng.randint(15, 120))
                add_payment(order, pend_date, method, "pending", amount)
            else:
                pay_date = o_date + timedelta(minutes=rng.randint(5, 90))
                add_payment(order, pay_date, method, "pending", amount)
            pending_idx += 1

    return payments


def generate_dataset(
    seed: int = 2026,
    num_customers: int = 50,
    num_orders: int = 200,
    num_products: int = 36,
) -> dict[str, list[dict[str, Any]]]:
    """Generate a deterministic, constraint-valid OLTP dataset for core.* tables."""
    rng = random.Random(seed)
    categories = _build_categories()
    customers = _build_customers(rng, num_customers=num_customers)
    products = _build_products(rng, num_products=num_products)
    orders, order_items = _build_orders_and_items(
        rng, customers=customers, products=products, num_orders=num_orders
    )
    payments = _build_payments(rng, orders=orders)

    return {
        "categories": categories,
        "customers": customers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
    }


def sql_literal(value: object) -> str:
    """Convert a Python scalar value into a PostgreSQL SQL literal."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return "'" + value.isoformat().replace("'", "''") + "'"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise TypeError(f"Unsupported type for SQL literal: {type(value).__name__}")


def _render_insert(
    table: str,
    columns: tuple[str, ...],
    rows: list[dict[str, Any]],
    batch_size: int = 500,
) -> str:
    if not rows:
        return ""
    col_list = ", ".join(columns)
    statements: list[str] = []
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        tuples_sql = [
            f"    ({', '.join(sql_literal(row[col]) for col in columns)})"
            for row in chunk
        ]
        values_block = ",\n".join(tuples_sql)
        statements.append(f"INSERT INTO core.{table} ({col_list})\nVALUES\n{values_block};")
    return "\n\n".join(statements)


def render_sql(dataset: dict[str, list[dict[str, Any]]], seed: int = 2026) -> str:
    """Render an idempotent PostgreSQL seed script wrapped in a single transaction."""
    lines: list[str] = [
        "BEGIN;",
        f"-- Deterministic local test seed data (seed={seed})",
        "-- Idempotent reload for core.* OLTP tables",
        (
            "TRUNCATE TABLE core.payments, core.order_items, core.orders, "
            "core.products, core.customers, core.categories CASCADE;"
        ),
        "",
    ]

    for table in ("categories", "customers", "products", "orders", "order_items", "payments"):
        insert_stmt = _render_insert(table, TABLE_COLUMNS[table], dataset[table])
        if insert_stmt:
            lines.append(insert_stmt)
            lines.append("")

    lines.append("COMMIT;")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate deterministic PostgreSQL seed SQL for core.* tables."
    )
    parser.add_argument("--seed", type=int, default=2026, help="PRNG seed (default: 2026)")
    parser.add_argument(
        "--customers", type=int, default=1000, help="Number of customers (default: 1000)"
    )
    parser.add_argument(
        "--products", type=int, default=10500, help="Number of products (default: 10500)"
    )
    parser.add_argument("--orders", type=int, default=5000, help="Number of orders (default: 5000)")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output SQL path (default: {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args(argv)

    dataset = generate_dataset(
        seed=args.seed,
        num_customers=args.customers,
        num_orders=args.orders,
        num_products=args.products,
    )
    sql = render_sql(dataset, seed=args.seed)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(sql + "\n", encoding="utf-8")
    print(
        f"Generated {args.output} (seed={args.seed}, "
        f"categories={len(dataset['categories'])}, "
        f"customers={len(dataset['customers'])}, "
        f"products={len(dataset['products'])}, "
        f"orders={len(dataset['orders'])}, "
        f"order_items={len(dataset['order_items'])}, "
        f"payments={len(dataset['payments'])})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
