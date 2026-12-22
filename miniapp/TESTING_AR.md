# 📝 تجربة بطاقة التقرير (Mini App) على اللابتوب

> لا تشغّل توكن البوت الحقيقي على اللابتوب — يتعارض مع الخادم ويوقف البوت عند المترجمين.

## مرة واحدة فقط
1. **بوت تجريبي:** من @BotFather ← `/newbot` ← احفظ التوكن.
2. **مجموعة تجريبية:** أنشئ مجموعة، أضف البوت التجريبي مشرفاً، واعرف معرّفها (يبدأ بـ `-100`).
3. **ملف الإعدادات:** انسخ `config.env.example` إلى `config.env` في `C:\Users\nalgu\medical-bot-clean`
   واكتب فيه بنفسك: `BOT_TOKEN` (التجريبي)، `ADMIN_IDS` (معرّفك)، `REPORTS_GROUP_ID` (المجموعة التجريبية).
   هذا الملف لا يُرفع إلى GitHub أبداً.
4. **أداة النفق (HTTPS مؤقت):**
   ```powershell
   winget install --id Cloudflare.cloudflared
   ```

## كل مرة تجرّب
1. في نافذة PowerShell أولى شغّل النفق واترك النافذة مفتوحة:
   ```powershell
   cloudflared tunnel --url http://localhost:8080
   ```
   انسخ الرابط الذي يظهر (`https://….trycloudflare.com`) وضعه في `config.env`:
   `MINIAPP_URL=https://….trycloudflare.com`  (الرابط يتغيّر في كل تشغيل للنفق).
2. في نافذة ثانية شغّل البوت:
   ```powershell
   cd C:\Users\nalgu\medical-bot-clean; git checkout feature/miniapp-report-card; python app.py
   ```
3. في تيليجرام افتح البوت التجريبي ← `/start` ← زر **«📝 تقرير جديد (بطاقة)»** (أو `/card`)
   ← «📝 فتح نموذج التقرير».

## معاينة الشكل فقط (بلا بوت ولا تيليجرام)
```powershell
python scripts/miniapp_preview.py
```
ثم افتح `http://127.0.0.1:8090/?demo=1` — الإرسال هنا لا يحفظ شيئاً.

## ما يدعمه النموذج في المرحلة 1
استشارة جديدة، مراجعة / عودة دورية، تأجيل موعد، حجز موعد — مع حالة التقرير الطبي
(«✅ يوجد تقرير» ⇒ يطلب البوت الصور في المحادثة بعد الإرسال ثم «✅ تم»).
الحفظ والنشر في المجموعة عبر نفس دالة البوت الحالية (`save_report_to_database`).
