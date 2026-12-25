def refund_allowed(order: dict, today: str) -> bool:
    if order["status"] != "paid" or order["refunded"]:
        return False
    return order["start_date"] > today or (
        order["created_at"] >= "2026-12-01" and order["progress_pct"] < 30
    )


def certificate_allowed(order: dict) -> bool:
    return order["status"] == "paid" and order["progress_pct"] >= 80 and not order.get("certificate_date")