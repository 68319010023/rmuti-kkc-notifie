# RMUTI-KKC Smart Notifier (แบบไม่ใช้ AI — 100% Rule-Based)

โปรแกรมเฝ้าประกาศจาก **มทร.อีสาน วิทยาเขตขอนแก่น** และ **คณะวิศวกรรมศาสตร์** แล้วคัดกรองเฉพาะเรื่องที่เกี่ยวกับ **นักศึกษาคณะวิศวกรรมศาสตร์ สาขาวิศวกรรมคอมพิวเตอร์ (หลักสูตรเทียบโอน)** โดยเฉพาะเรื่อง **ลงทะเบียนเรียน/วิชาการ** และ **กิจกรรมนักศึกษา** พร้อมดึงวันที่/เดดไลน์ภาษาไทยออกมาเน้นให้เห็นชัดๆ แล้วส่งเข้า **Discord** อัตโนมัติผ่าน **GitHub Actions** (ฟรี 100% ไม่ต้องใช้ AI API Key)

---

## แหล่งข่าวที่รองรับตอนนี้

| แหล่งข่าว | ประเภท | สถานะเริ่มต้น |
| :--- | :--- | :--- |
| เว็บ มทร.ขอนแก่น — หมวดนักศึกษา (`web.kkc.rmuti.ac.th/news?category=35`) | Inertia JSON | เปิดใช้งานเลย |
| เว็บ มทร.ขอนแก่น — ข่าวประชาสัมพันธ์ (`web.kkc.rmuti.ac.th/news?category=41`) | Inertia JSON | เปิดใช้งานเลย |
| เว็บ มทร.ขอนแก่น — รวมข่าว (`web.kkc.rmuti.ac.th/news`) | Inertia JSON | เปิดใช้งานเลย |
| เว็บคณะวิศวกรรมศาสตร์ (`eng.rmuti.ac.th`) | WordPress REST API | เปิดใช้งานเลย |
| เพจ Facebook วิทยาเขต (`facebook.com/Rmutikhonkaen`) | RSS Feed / Playwright | รอใส่ลิงก์ RSS หรือเปิด Direct |
| เพจ Facebook คณะวิศวกรรมศาสตร์ (`facebook.com/eng.rmuti.kkc`) | RSS Feed / Playwright | รอใส่ลิงก์ RSS หรือเปิด Direct |
| เพจ Facebook สาขาวิศวะคอม ECP (`facebook.com/ecp.eng.rmuti.ac.th`) | RSS Feed / Playwright | แจ้งทุกโพสต์สาขา (ตัดเฉพาะคำขยะ) |

---

## วิธีตั้งค่าใช้งานบน GitHub (รันอัตโนมัติ 24 ชม. ฟรี)

### ขั้นที่ 1: สร้าง Discord Webhook
1. เปิดเซิร์ฟเวอร์ Discord ของนาย ➔ เลือกห้องที่อยากให้บอทส่งแจ้งเตือน ➔ กด **Edit Channel (ตั้งค่าช่อง)**
2. ไปที่ **Integrations (การเชื่อมต่อ)** ➔ **Webhooks** ➔ **New Webhook**
3. กด **Copy Webhook URL** เก็บไว้

### ขั้นที่ 2: เอาโค้ดขึ้น GitHub Repository
1. สร้าง Repository ใหม่บน GitHub (ตั้งเป็น Private ได้)
2. Push โฟลเดอร์ `d:\Khon Kaen` ขึ้น GitHub:
   ```powershell
   git init
   git add .
   git commit -m "Initial RMUTI-KKC Smart Notifier"
   git branch -M main
   git remote add origin https://github.com/<USERNAME>/<REPO_NAME>.git
   git push -u origin main
   ```

### ขั้นที่ 3: ใส่ Secrets ใน GitHub
ไปที่ Repo บน GitHub ➔ **Settings** ➔ **Secrets and variables** ➔ **Actions** ➔ **New repository secret**

| ชื่อ Secret | จำเป็นไหม | ค่าที่ใส่ |
| :--- | :---: | :--- |
| `DISCORD_WEBHOOK_URL` | ใส่ถ้าใช้ Discord | ลิงก์ Webhook ของห้อง Discord |
| `NTFY_TOPIC` | ใส่ถ้าใช้ ntfy.sh | ชื่อ Topic ลับสำหรับแอปมือถือ **ntfy** (ตั้งแบบเดายาก เช่น `rmuti-ecp-x9k4m2`) |
| `NTFY_SERVER` | ตัวเลือก | ค่าเริ่มต้นคือ `https://ntfy.sh` (ไม่ต้องใส่ก็ได้) |
| `FB_RMUTIKKC_RSS_URL` | ตัวเลือก | ลิงก์ RSS ของเพจ `https://www.facebook.com/Rmutikhonkaen` |
| `FB_ENG_KKC_RSS_URL` | ตัวเลือก | ลิงก์ RSS ของเพจ `https://www.facebook.com/eng.rmuti.kkc` |
| `FB_ECP_KKC_RSS_URL` | ตัวเลือก | ลิงก์ RSS ของเพจสาขา `https://www.facebook.com/ecp.eng.rmuti.ac.th/` |
| `DISCORD_MENTION_USER_ID` | ตัวเลือก | Discord User ID ของนาย (ให้บอทแท็ก `<@ID>` เมื่อมีประกาศ **🚨 ด่วน**) |

> **วิธีใช้แจ้งเตือนมือถือตรงๆ ด้วย ntfy.sh (ฟรี ไม่ต้องสมัครบัญชี + มีปุ่ม 1 คลิกเพิ่มลง Google Calendar):**
> 1. โหลดแอป **ntfy** บน Android (Play Store) หรือ iOS (App Store)
> 2. กดปุ่ม **`+`** แล้วตั้งชื่อ Topic แบบส่วนตัวที่คนอื่นเดาไม่ได้ (เช่น `rmuti-kkc-ecp-7x9m2q`) ➔ กด **Subscribe**
> 3. นำชื่อ Topic นั้นไปใส่ใน GitHub Secret ชื่อ `NTFY_TOPIC`
> 4. ทดสอบกด **Run workflow ➔ `test_notify`** ➔ แจ้งเตือนจะเด้งเข้ามือถือพร้อมปุ่ม **"เปิดประกาศ"** และ **"📅 เพิ่มลงปฏิทิน"** ทันที!

> **วิธีสร้างลิงก์ RSS สำหรับเพจ Facebook (เพื่อให้ GitHub Actions ดึงได้นิ่งๆ ไม่โดนบล็อก):**
> - นำลิงก์ `https://www.facebook.com/Rmutikhonkaen` และ `https://www.facebook.com/eng.rmuti.kkc` ไปแปลงเป็น RSS Feed ผ่านบริการอย่าง [FetchRSS](https://fetchrss.com/), [RSS.app](https://rss.app/) หรือ RSS-Bridge
> - จากนั้นนำลิงก์ `.xml` / RSS ที่ได้มาใส่ใน GitHub Secrets (`FB_RMUTIKKC_RSS_URL` และ `FB_ENG_KKC_RSS_URL`) หรือวางในไฟล์ `config.yaml`

### ขั้นที่ 4: ทดสอบรันครั้งแรกบน GitHub
1. ไปที่แท็บ **Actions** ➔ เลือก **RMUTI-KKC Announcement Notifier**
2. กด **Run workflow** ➔ เลือก mode เป็น `test_discord` เพื่อเช็กว่าเข้าห้อง Discord ถูกต้อง
3. (แนะนำ) กด **Run workflow** อีกครั้ง เลือก mode เป็น `init_seen` เพื่อบันทึกข่าวเก่าไว้ก่อน จะได้ไม่เด้งรัวๆ จากนั้นระบบจะเช็กข่าวใหม่ให้เองทุกๆ 30 นาที!

---

## วิธีทดสอบรันบนเครื่องคอมตัวเอง (Windows PowerShell)

```powershell
# 1) ติดตั้งแพ็กเกจ (ใช้แค่ 3 ตัวเบาๆ)
pip install -r requirements.txt

# 2) ทดสอบดึงข่าวจริง + ดูผลการคัดกรอง (ไม่ส่งเข้า Discord)
python -m src.main --dry-run --ignore-seen -v

# 3) ทดสอบส่งเข้า Discord
$env:DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
python -m src.main --test-discord
```

---

## ตัวเลือกเสริม (ฟรี 100% ไม่ใช้ AI)

### 1. ดึงเพจ Facebook โดยตรงบนเครื่องคอม (Playwright)
หากไม่อยากใช้เว็บแปลง RSS สามารถรันบนเครื่องตัวเองด้วย Playwright ได้:
```powershell
pip install playwright
playwright install chromium
```
แล้วเปลี่ยน `enabled: true` ใน `fb_rmutikkc_direct` และ `fb_eng_kkc_direct` ในไฟล์ `config.yaml`

### 2. อ่านข้อความในรูปโปสเตอร์ประชาสัมพันธ์ (Tesseract OCR)
- ใน `config.yaml` เปลี่ยน `settings.ocr.enabled: true`
- บน GitHub Actions: เอาเครื่องหมาย `#` ออกจาก step `Install Tesseract OCR` ในไฟล์ `.github/workflows/notify.yml`

### 3. ปรับแต่งคำคัดกรองเอง
แก้ได้ทั้งหมดในไฟล์ `config.yaml` ใต้หัวข้อ `filters:` เช่น อยากเพิ่มคำว่า `สหกิจ`, `ฝึกงาน`, `หอพัก` หรือตัดข่าวที่ไม่สนใจทิ้งเพิ่ม ก็แค่เติมคำลงไปได้เลย

---

## การรันชุดทดสอบ (Unit Tests)

```powershell
python -m unittest discover -s tests -v
```
