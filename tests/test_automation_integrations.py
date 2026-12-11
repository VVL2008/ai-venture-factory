import hashlib
import hmac
import importlib.util
import json
import os
import io
import zipfile
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"operator"))
from feature_flags import FeatureFlags, FeatureDisabled
from file_intake import validate_xlsx, store_xlsx, InvalidWorkbook
from payment_gateway import verify_hmac_webhook, parse_payment_event, validate_payment_for_order, PaymentRejected
from marketing import MarketingConsent, can_send_marketing, require_marketing_consent
from ai_gateway import complete
from tax_receipts import TaxPartner, ReceiptRequest

class IntegrationTests(unittest.TestCase):
 def test_all_features_off_by_default(self):
  names=["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED","AI_ENABLED","AI_DATA_TRANSFER_REVIEWED","PAYMENTS_ENABLED","PAYMENT_PROVIDER_REVIEWED","TAX_PARTNER_ENABLED","TAX_PARTNER_AUTHORIZED","MARKETING_ENABLED"]
  old={n:os.environ.pop(n,None) for n in names}
  try:
   flags=FeatureFlags.from_env()
   for key in ["files","ai","payments","tax","marketing"]:
    with self.assertRaises(FeatureDisabled): flags.require(key)
  finally:
   for n,v in old.items():
    if v is not None: os.environ[n]=v
 def test_xlsx_validation_and_private_storage(self):
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ[key]="1"
  stream=io.BytesIO()
  with zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED) as archive:
   archive.writestr("[Content_Types].xml",'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
   archive.writestr("xl/workbook.xml",'<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets><sheet name="Товары" sheetId="1"/></sheets></workbook>')
  data=stream.getvalue()
  meta=validate_xlsx(data); self.assertEqual(meta["sheets"],1)
  with tempfile.TemporaryDirectory() as td:
   path,info=store_xlsx(data,td,scanner=lambda content: True)
   self.assertTrue(path.exists()); self.assertEqual(path.stat().st_mode&0o777,0o600)
   self.assertEqual(Path(td).stat().st_mode&0o777,0o700)
 def test_file_storage_fails_closed(self):
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ.pop(key,None)
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaises(FeatureDisabled): store_xlsx(b"bad",td)
 def test_ai_and_tax_fail_closed(self):
  for key in ["AI_ENABLED","AI_DATA_TRANSFER_REVIEWED","TAX_PARTNER_ENABLED","TAX_PARTNER_AUTHORIZED"]:
   os.environ.pop(key,None)
  with self.assertRaises(FeatureDisabled): complete("тест")
  with self.assertRaises(FeatureDisabled): TaxPartner().issue_receipt(ReceiptRequest(1,90000,"Услуга","individual"))
 def test_invalid_xlsx_is_rejected_before_scanner_runs(self):
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ[key]="1"
  called=[]
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaises(InvalidWorkbook):
    store_xlsx(b"not an xlsx",td,scanner=lambda content: called.append(True) or True)
  self.assertEqual(called,[])
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ.pop(key,None)
 def test_file_storage_requires_scanner(self):
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ[key]="1"
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaises(InvalidWorkbook): store_xlsx(b"bad",td)
  for key in ["FILE_INTAKE_ENABLED","PD_FILE_STORAGE_REVIEWED","FILE_ANTIVIRUS_REVIEWED"]:
   os.environ.pop(key,None)
 def test_invalid_xlsx_rejected(self):
  with self.assertRaises(InvalidWorkbook): validate_xlsx(b"not excel")
  with self.assertRaises(InvalidWorkbook): validate_xlsx(b"")
 def test_webhook_signature_and_replay_window(self):
  body=b'{"event_id":"evt1","order_id":7,"amount_kopecks":90000,"currency":"RUB","status":"succeeded"}'
  ts=str(int(time.time())); secret="test-secret"
  sig=hmac.new(secret.encode(),ts.encode()+b"."+body,hashlib.sha256).hexdigest()
  self.assertTrue(verify_hmac_webhook(body,sig,secret,ts))
  self.assertFalse(verify_hmac_webhook(body,sig,secret,str(int(ts)-1000)))
  self.assertFalse(verify_hmac_webhook(body,"bad",secret,ts))
 def test_payment_event_validation(self):
  body=json.dumps({"event_id":"e1","order_id":7,"amount_kopecks":90000,"currency":"RUB","status":"succeeded"}).encode()
  event=parse_payment_event(body); validate_payment_for_order(event,7,90000)
  with self.assertRaises(PaymentRejected): validate_payment_for_order(event,7,100)
  bad=body.replace(b"succeeded",b"pending")
  with self.assertRaises(PaymentRejected): parse_payment_event(bad)
 def test_marketing_requires_explicit_current_consent(self):
  now="2026-12-10T10:00:00+00:00"
  self.assertTrue(can_send_marketing(MarketingConsent("telegram","marketing",now),"telegram"))
  self.assertFalse(can_send_marketing(MarketingConsent("telegram","marketing",None),"telegram"))
  self.assertFalse(can_send_marketing(MarketingConsent("telegram","marketing",now,"2026-12-10T11:00:00+00:00"),"telegram"))
  self.assertFalse(can_send_marketing(MarketingConsent("email","marketing",now),"telegram"))
  self.assertFalse(can_send_marketing(MarketingConsent("telegram","service",now),"telegram"))
  os.environ.pop("MARKETING_ENABLED",None)
  with self.assertRaises(FeatureDisabled):
   require_marketing_consent(MarketingConsent("telegram","marketing",now),"telegram")

if __name__=="__main__": unittest.main()
