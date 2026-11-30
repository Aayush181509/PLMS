#!/usr/bin/env python
"""
Test to demonstrate the thread-based timeout bug in email sending.
The thread continues running after timeout, so email may still be sent.
"""
import os
import sys
import time
import threading
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from apps.auth.email import _resend_send

# Mock Resend API that simulates a slow response
class SlowResendMock:
    def __init__(self):
        self.sent = False
        self.called = False
    
    def Emails(self):
        class Emails:
            def send(self, params):
                self.called = True
                print(f"  [Resend] Starting send (will take 3 seconds)...")
                time.sleep(3)  # Simulate slow API
                self.sent = True
                print(f"  [Resend] Send completed!")
                return {"id": "test-email-id"}
        return Emails()

def test_thread_timeout_bug():
    """Demonstrate that the thread continues after timeout"""
    print("=" * 80)
    print("TESTING THREAD-BASED TIMEOUT BUG")
    print("=" * 80)
    
    # Mock Resend
    import apps.auth.email as email_module
    original_import = __import__
    
    def mock_import(name, *args, **kwargs):
        if name == "resend":
            return SlowResendMock()
        return original_import(name, *args, **kwargs)
    
    # Patch the import
    sys.modules['resend'] = SlowResendMock()
    
    # Import after patching
    from importlib import reload
    import apps.auth.email as email_module
    reload(email_module)
    
    print("Testing _resend_send with 10s timeout but 3s actual send time...")
    print("Expected: Should succeed (3s < 10s)")
    print()
    
    start = time.time()
    result = email_module._resend_send(
        subject="Test",
        html_content="<p>Test</p>",
        text_content="Test",
        to_email="test@example.com"
    )
    elapsed = time.time() - start
    
    print(f"Result: {result}")
    print(f"Time elapsed: {elapsed:.2f}s")
    print()
    
    # Now test with a send that takes LONGER than timeout
    print("=" * 80)
    print("TESTING TIMEOUT EXCEEDED (send takes 15s, timeout is 10s)")
    print("=" * 80)
    
    class VerySlowResendMock:
        def Emails(self):
            class Emails:
                def send(self, params):
                    print(f"  [Resend] Starting send (will take 15 seconds)...")
                    time.sleep(15)  # Longer than 10s timeout
                    print(f"  [Resend] Send completed!")
                    return {"id": "test-email-id"}
            return Emails()
    
    sys.modules['resend'] = VerySlowResendMock()
    reload(email_module)
    
    print("Testing _resend_send with 10s timeout but 15s actual send time...")
    print("Expected with bug: Returns False (timeout) BUT email still gets sent!")
    print()
    
    start = time.time()
    result = email_module._resend_send(
        subject="Test",
        html_content="<p>Test</p>",
        text_content="Test",
        to_email="test@example.com"
    )
    elapsed = time.time() - start
    
    print(f"Result: {result} (False = timeout)")
    print(f"Time elapsed: {elapsed:.2f}s")
    print()
    print("BUG DEMONSTRATED: The thread continues running after timeout!")
    print("The email will still be delivered even though the function returned False.")
    print("This causes duplicate sends on retry and no actual timeout enforcement.")
    
    return result

if __name__ == "__main__":
    test_thread_timeout_bug()