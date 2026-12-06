"""v68 ผู้ใช้ลบบัญชีและข้อมูลของตัวเองได้ในหน้าตั้งค่า (สิทธิ์ตาม พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล / PDPA)

ลบอะไรบ้าง
  - บัญชี (ชื่อ อีเมล รหัสผ่าน รหัสกู้คืน) + การล็อกอินค้างทุกเครื่อง + ลิงก์ตั้งรหัสใหม่
  - ผลแบบประเมิน ประวัติแชต บันทึกความรู้สึก ปฏิทิน การแจ้งเตือน ประวัติความยินยอม ฯลฯ
    (ในไฟล์ .db ลบตาม ON DELETE CASCADE / บน Supabase ลบ app_users -> app_sessions, app_password_resets ตามไป + ลบ app_rows ของผู้ใช้)
  - (ติ๊กไว้เป็นค่าเริ่มต้น) ข้อมูลวิจัยที่เก็บไปแล้ว: แถวใน research_* ที่ participant = รหัสแทนตัวตนของผู้ใช้คนนี้

ลำดับ: ลบบน Supabase ก่อน (ไม่สำเร็จ = ไม่ลบอะไรเลย ให้ลองใหม่) แล้วค่อยลบในไฟล์
  ไม่อย่างนั้นถ้าลบในไฟล์แล้วแต่ Supabase ยังอยู่ รีสตาร์ตครั้งหน้าบัญชีจะกลับมา
  ข้อมูลวิจัยลบแบบพยายามเต็มที่ ถ้าไม่สำเร็จ บอกผู้ใช้ให้ติดต่อผู้พัฒนา (บัญชีถูกลบไปแล้วตามที่ขอ)
"""
import urllib.parse

from . import account_store as A
from . import data_store as D
from . import research_log
from .security import verify_password

CONFIRM_WORD = "ลบบัญชี"


class DeleteError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _delete_research(conn, user_id: str) -> bool:
    research_log.flush(5.0)  # ส่งที่ค้างในคิวก่อน จะได้ไม่มีแถวใหม่โผล่หลังลบ
    p = research_log.pid(user_id)
    if research_log.mode() != "supabase":
        conn.execute("DELETE FROM research_logs WHERE json_extract(row_json, '$.participant') = ?", (p,))
        return True
    ok = True
    for t in research_log.TABLES:
        try:
            A._request("DELETE", f"{t}?participant=eq.{urllib.parse.quote(p, safe='')}", prefer="return=minimal")
        except A.StoreError as err:
            if err.status == 404 or "PGRST205" in err.message or "42P01" in err.message:
                continue  # ไม่มีตารางนี้บน Supabase (เช่น ยังไม่ได้สร้าง research_journal) = ไม่มีอะไรให้ลบ
            ok = False
            print(f"⚠️ ลบข้อมูลวิจัย ({t}) ไม่สำเร็จ: {err.status} {err.message[:100]}")
    return ok


def delete_account(conn, user_id: str, password: str, confirm: str, delete_research: bool = True) -> dict:
    if (confirm or "").strip() != CONFIRM_WORD:
        raise DeleteError(400, f'พิมพ์คำว่า "{CONFIRM_WORD}" ในช่องยืนยันให้ถูกต้อง')
    r = conn.execute("SELECT password_hash FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not r or not verify_password(password or "", r["password_hash"]):
        raise DeleteError(400, "รหัสผ่านไม่ถูกต้อง")
    q = urllib.parse.quote(user_id, safe="")
    with D._flush_lock:  # กันเธรดส่งข้อมูลอัปโหลดแถวของผู้ใช้คนนี้ขึ้นไปใหม่ระหว่างลบ
        try:
            if D.enabled():
                A._request("DELETE", f"app_rows?user_id=eq.{q}", prefer="return=minimal")
            if A.enabled():
                A._request("DELETE", f"app_users?user_id=eq.{q}", prefer="return=minimal")
        except A.StoreError as err:
            print(f"⚠️ ลบบัญชีไม่สำเร็จ ลบบน Supabase ไม่ได้: {err.status} {err.message[:120]}")
            raise DeleteError(503, "ระบบลบข้อมูลขัดข้องชั่วคราว ยังไม่ได้ลบอะไร กรุณาลองใหม่อีกครั้ง") from None
        research_ok = _delete_research(conn, user_id) if delete_research else None
        last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM sync_queue").fetchone()[0]
        conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))  # ตารางอื่นลบตาม ON DELETE CASCADE
        conn.execute("DELETE FROM sync_queue WHERE id > ?", (last,))  # ลบบน Supabase ไปแล้วทีเดียว ไม่ต้องส่งทีละแถว
        conn.commit()
    print("🗑️ ผู้ใช้ลบบัญชีและข้อมูลของตัวเอง 1 บัญชี" + ("" if research_ok in (True, None) else " (ข้อมูลวิจัยลบไม่ครบ)"))
    msg = "ลบบัญชีและข้อมูลทั้งหมดของคุณแล้ว ขอบคุณที่ใช้ PSYNEST นะครับ"
    if research_ok is False:
        msg += " (ข้อมูลวิจัยบางส่วนลบไม่สำเร็จ กรุณาติดต่อผู้พัฒนาโครงงานให้ลบให้)"
    return {"ok": True, "research_deleted": research_ok, "message": msg}
