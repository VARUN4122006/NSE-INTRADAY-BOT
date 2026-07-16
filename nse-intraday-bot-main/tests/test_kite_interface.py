import pytest
from kite_interface import PaperKite

def test_paper_kite_margins():
    client = PaperKite(initial_capital=50000.0)
    margin_info = client.margins()
    assert margin_info["equity"]["available"]["live_balance"] == 50000.0
    assert margin_info["equity"]["available"]["cash"] == 50000.0
    assert margin_info["equity"]["utilised"]["debits"] == 0.0

def test_paper_kite_market_order_fill():
    client = PaperKite(initial_capital=100000.0)
    
    # Place a buy market order
    order_id = client.place_order(
        tradingsymbol="NIFTY26JUN24500CE",
        quantity=50,
        transaction_type="BUY",
        order_type="MARKET",
        exchange="NFO",
        product="MIS"
    )
    
    assert order_id.startswith("paper_")
    
    # Retrieve orders and verify order details
    all_orders = client.orders()
    assert len(all_orders) == 1
    order = all_orders[0]
    assert order["order_id"] == order_id
    assert order["status"] == "COMPLETE"
    assert order["filled_quantity"] == 50
    assert order["average_price"] > 0
    
    # Verify position is created
    pos_data = client.positions()
    assert "net" in pos_data
    net_positions = pos_data["net"]
    assert len(net_positions) == 1
    pos = net_positions[0]
    assert pos["tradingsymbol"] == "NIFTY26JUN24500CE"
    assert pos["quantity"] == 50

def test_paper_kite_cancel_pending_order():
    client = PaperKite(initial_capital=100000.0)
    
    # Place a pending trigger SL-M order
    order_id = client.place_order(
        tradingsymbol="NIFTY26JUN24500CE",
        quantity=50,
        transaction_type="SELL",
        order_type="SL-M",
        trigger_price=150.0,
        exchange="NFO",
        product="MIS"
    )
    
    all_orders = client.orders()
    assert len(all_orders) == 1
    assert all_orders[0]["status"] == "TRIGGER PENDING"
    
    # Cancel the order
    cancel_res = client.cancel_order(variety="regular", order_id=order_id)
    assert cancel_res == order_id
    
    all_orders_after = client.orders()
    assert all_orders_after[0]["status"] == "CANCELLED"
