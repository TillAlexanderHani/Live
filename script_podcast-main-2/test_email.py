#!/usr/bin/env python3
"""
Test email configuration
"""

import smtplib
import os
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime

def test_email():
    """Test email sending"""
    try:
        # Get email config from environment
        email_from = os.getenv("EMAIL_FROM")
        email_to = os.getenv("EMAIL_TO") 
        email_password = os.getenv("EMAIL_PASSWORD")
        
        print(f"EMAIL_FROM: {email_from}")
        print(f"EMAIL_TO: {email_to}")
        print(f"EMAIL_PASSWORD: {'*' * len(email_password) if email_password else 'Not set'}")
        
        if not all([email_from, email_to, email_password]):
            print("❌ Missing email credentials!")
            print("Set these environment variables:")
            print("  export EMAIL_FROM='your-email@gmail.com'")
            print("  export EMAIL_TO='recipient@email.com'")
            print("  export EMAIL_PASSWORD='your-app-password'")
            return False
        
        print("📧 Sending test email...")
        
        # Create test email
        msg = MIMEMultipart()
        msg['From'] = email_from
        msg['To'] = email_to
        msg['Subject'] = "🧪 Podcast Pipeline Test Email"
        
        body = f"""📧 TEST EMAIL FROM PODCAST PIPELINE

This is a test email to verify your email configuration is working.

✅ Email settings are configured correctly!
⏰ Sent at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

If you received this, your podcast summaries will be delivered automatically.

---
🤖 Podcast Pipeline Test
"""
        
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(email_from, email_password)
            server.send_message(msg)
        
        print("✅ Test email sent successfully!")
        print(f"📬 Check your inbox at: {email_to}")
        return True
        
    except Exception as e:
        print(f"❌ Email test failed: {e}")
        return False

if __name__ == "__main__":
    test_email()


    # First, get NEW credentials, then run:
#export EMAIL_FROM="tillalxndr@gmail.com"
#export EMAIL_TO="till.han@gmail.com"
#export EMAIL_PASSWORD="ktvv zzti gnky yplp"
#export OPENAI_API_KEY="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"

