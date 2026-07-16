"""
Daily Zerodha Access Token Refresher
Run this every morning before 9 AM IST.

Usage:
    python token_refresh.py

It will:
1. Print the Zerodha login URL
2. You login in your browser
3. Copy the `request_token` from the redirect URL
4. Paste it here — .env is auto-updated
"""

import os
import re
import webbrowser
from dotenv import load_dotenv, set_key

load_dotenv()

API_KEY = os.getenv("ZERODHA_API_KEY", "").strip()
API_SECRET = os.getenv("ZERODHA_API_SECRET", "").strip()

if not API_KEY or not API_SECRET:
    print("❌ ZERODHA_API_KEY and ZERODHA_API_SECRET must be set in .env first.")
    exit(1)

try:
    from kiteconnect import KiteConnect
except ImportError:
    print("❌ kiteconnect not installed. Run: pip install kiteconnect")
    exit(1)

kite = KiteConnect(api_key=API_KEY)
login_url = kite.login_url()

print("\n" + "="*60)
print("  zAck Trading Bot — Daily Token Refresh")
print("="*60)
print(f"\n📌 Step 1: Open this URL in your browser:\n\n  {login_url}\n")

try:
    webbrowser.open(login_url)
    print("  (Browser opened automatically)")
except Exception:
    pass

print("\n📌 Step 2: Login to Zerodha with your credentials + TOTP.")
print("  After login, you'll be redirected to a URL like:")
print("  https://127.0.0.1/?request_token=XXXXXXXX&action=login&status=success\n")

raw = input("📌 Step 3: Paste the FULL redirect URL (or just the request_token): ").strip()

# Extract request_token from URL or use directly
match = re.search(r'request_token=([A-Za-z0-9]+)', raw)
request_token = match.group(1) if match else raw

print(f"\n⏳ Generating session with request_token: {request_token[:8]}...")

try:
    data = kite.generate_session(request_token, api_secret=API_SECRET)
    access_token = data["access_token"]
    
    # Update .env file
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    set_key(env_path, "ZERODHA_ACCESS_TOKEN", access_token)
    
    print(f"\n✅ Access token generated and saved to .env")
    print(f"   Token (first 8 chars): {access_token[:8]}...")
    print(f"   Valid until: midnight tonight (IST)")
    print(f"\n🚀 You can now run: python trading_bot.py\n")

except Exception as e:
    print(f"\n❌ Failed to generate session: {e}")
    print("   Make sure you pasted the correct request_token and try again.")
    exit(1)
