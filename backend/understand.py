"""v47/v48 "เข้าใจเรื่องก่อน แล้วค่อยตอบ" — เรียก Ollama ครั้งเดียวต่อข้อความ

v48: ตัดเฉพาะกล่องที่ผิดกฎแทนการเรียก LLM ใหม่ทั้งคำตอบ, จำประเด็นที่แยกได้ข้ามข้อความ,
     ไม่ถาม "รู้สึกยังไง" ซ้ำกับที่ผู้ใช้บอกแล้ว, ปกติตอบ 2 กล่อง (เร็วขึ้น), ภาษาพูดเป็นธรรมชาติขึ้น

ปัญหาของ v46 (วัดจริงบน RTX 4060 + gemma2):
  - ข้อความหนึ่งเรียก LLM 2 ครั้งต่อกัน (เลือกหัวข้อ แล้วเลือก/เกลาคำตอบ) ใช้ 6-11 วินาที
  - LLM เลือกได้แค่คำตอบสำเร็จรูป ถ้าระบบกฎเข้าใจเรื่องผิด (เช่น "ปัญหาเรื่อง" มีคำว่า "หาเรื่อง") คำตอบก็ผิดเรื่องทั้งชุด
  - ด่านตรวจทิ้งคำตอบของ LLM บ่อย (6 ใน 11 ครั้ง) แล้วกลับไปใช้ร่างของระบบ = รอฟรีหลายวินาที

v47 ทำในการเรียกครั้งเดียว:
  1) แยกประเด็นที่ผู้ใช้เล่า (สูงสุด 3 เรื่อง: เรื่องอะไร / ใคร / รู้สึกยังไง) และเลือกประเด็นหลัก
  2) บอกว่าผู้ใช้ต้องการอะไร (ระบาย / ขอวิธี / ถาม / แก้ความเข้าใจ / คุยเล่น) และหัวข้อจากรายการที่มี
  3) เขียนคำตอบ 2-3 กล่องที่พูดถึงเรื่องจริงของผู้ใช้ โดยใช้ร่างของระบบกฎและคำตอบที่อนุมัติแล้วเป็นข้อมูลประกอบ
แล้วตรวจด้วยด่านความปลอดภัยเดิม (คำต้องห้าม เบอร์โทร อ้างเป็นคน/หมอ ฯลฯ) ไม่ผ่าน -> ใช้ร่างของระบบกฎ
ภาวะวิกฤตไม่มาถึงไฟล์นี้ (ai.reply_to_chat ตอบด้วยข้อความตายตัวก่อน)
"""
import difflib
import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict

from .chatbot import KNOWLEDGE
from .privacy import scrub

OK_HOTLINES = {"1323", "1300", "1663", "1669", "191"}  # สายด่วนจริงที่บอทใช้อยู่แล้ว + 1663 ปรึกษาท้องไม่พร้อม
ALLOWED_WANTS = ("vent", "advice", "ask", "correct", "chat")
MAX_PART_CHARS = 240
MAX_TOTAL_CHARS = 600
HISTORY_LINES = 8              # จำนวนบรรทัดบทสนทนาล่าสุดที่ส่งให้ LLM (บอท 1 รอบ = 1 บรรทัด)
BOT_LINE_CHARS = 150           # ข้อความของบอทในบทสนทนาเก่าตัดให้สั้น (ประหยัดโทเคน ให้ลงหน่วยความจำ 2048)
USER_LINE_CHARS = 400
PROMPT_BUDGET = 850            # ความยาว (ตัวอักษร) ของส่วนที่เปลี่ยนทุกข้อความ กันรวมกับระบบแล้วเกิน num_ctx
# v71 วัดด้วย gemma4:e4b: SYSTEM ~1460 โทเคน + ส่วนนี้ 850 ตัวอักษร ~280 + คำตอบ 280 = ~2040 (num_ctx 2048)
#     เดิม 1200 ตัวอักษร (~390 โทเคน) บทสนทนายาวๆ เกิน num_ctx -> คำตอบถูกตัดกลางคัน
REPEAT_CHARS = 18              # ท่อนที่ซ้ำกับที่บอทเคยพูดยาวเกินนี้ = พูดซ้ำ ตัดทิ้ง
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")
FOREIGN_RE = re.compile("[가-힯぀-ヿ一-鿿Ѐ-ӿ]")  # เกาหลี ญี่ปุ่น จีน รัสเซีย (gemma2 หลุดมาบ้าง)
LISTISH_RE = re.compile(r"^\s*([-•*]|\d+[.)])\s")
# ลดทอนความรู้สึกของผู้ใช้ (เช่น "เพื่อนโทษกันเป็นเรื่องปกติไหม" "แย่ใจขนาดนี้เหรอ") = ห้ามเด็ดขาดสำหรับแชทบอทสุขภาพใจ
DISMISS_RE = re.compile(r"(ก็|มัน|นี่)เป็นเรื่องปกติ(ไหม|มั้ย|หรือเปล่า|นะ|แหละ)|(ขนาดนี้|ขนาดนั้น)(เลย)?(เหรอ|หรอ)|แค่นี้เอง|คิดมากไป|"
                        r"ไม่เห็นเป็นไร|อย่าไปใส่ใจ|ช่างมัน|ไม่ใช่เรื่องใหญ่|เรื่องเล็ก|ใครๆ ก็เจอ|ใครก็เจอ")
BAD_COMFORT = ("เดี๋ยวก็ผ่านไป", "อย่าคิดมาก", "มีคนรักคุณ", "สู้ๆ นะ", "อย่าเศร้า", "เข้มแข็งไว้", "ทุกอย่างจะดีขึ้นเอง")
HUMAN_CLAIM_RE = re.compile(r"ผม(เป็น|คือ)(มนุษย์|คนจริง|นักจิตวิทยา|จิตแพทย์|หมอ|แพทย์|ครู)|ในฐานะ(หมอ|แพทย์|นักจิตวิทยา)")
# แนะนำให้ไปคุยกับใคร (คนที่ไว้ใจ) ไม่นับว่า "พูดถึงคนที่ผู้ใช้ไม่ได้เล่า"
SUPPORT_RE = re.compile(r"(คุยกับ|เล่าให้|ปรึกษา|บอก|ขอให้|ขอความช่วยเหลือจาก|ระบายกับ|หา|แจ้ง|ติดต่อ)\s?(คน|ผู้)?\S{0,14}?"
                        r"(ครอบครัว|เพื่อนสนิท|เพื่อน|ครูแนะแนว|ครูที่ไว้ใจ|ครู|ผู้ใหญ่|พ่อแม่|พ่อ|แม่|พี่|ญาติ|ผู้ปกครอง)"
                        r"(\S{0,6}(หรือ|และ|กับ)\S{0,12})?")  # "เล่าให้เพื่อนสนิทหรือครอบครัวฟัง" = แนะนำคนที่ไว้ใจ 2 กลุ่ม
ADVICE_RE = re.compile(r"ทำ(ไง|ยังไง|อย่างไร)ดี|ควร(ทำ|จะ|พูด|เริ่ม|บอก)|ไม่รู้จะ(ทำ|เริ่ม|พูด)|ขอวิธี|มีวิธี|แนะนำหน่อย|"
                       r"ช่วยคิด|ยังไงดี|ทำไงให้|จะทำยังไง|จะแก้|แก้ยังไง|ประโยค")
ADVICE_GIVEN_RE = re.compile(r"ลอง|เริ่มจาก|วิธี|เช่น|อาจจะ|อาจ(ช่วย|ทำ)|แนะนำ|ทักไป|บอกเขา|คุยกับ|\"")
GENERIC_PEOPLE_RE = re.compile(r"(กลุ่ม)?เพื่อน(ที่)?สนิท|กลุ่มเพื่อน|เพื่อนๆ|คนที่(ไว้ใจ|สนิท|คุ้นเคย)|คนรู้จัก")  # v78
SKIP_INTENTS = ("greeting", "thanks", "goodbye", "empty")

# หมวดหัวข้อแบบสั้นให้ LLM เลือก (รายการเต็ม 53 หัวข้อยาวเกินจะลงหน่วยความจำ 2048 โทเคน) ชื่อซ้ายคือหัวข้อในคลังความรู้
TOPIC_CHOICES = {
    "relationship": "แฟน", "family_conflict": "บ้านทะเลาะ", "family_pressure": "บ้านกดดัน", "sibling_favoritism": "ลำเอียง",
    "friend_drift": "ทะเลาะกับเพื่อน", "excluded_group": "", "bullying": "", "cyberbullying": "", "loneliness": "",
    "study_stress": "", "exam_fail": "สอบ", "future": "", "workload": "งานครู", "colleague_conflict": "เพื่อนร่วมงาน",
    "burnout": "", "finance": "", "grief": "สูญเสีย สัตว์เลี้ยงหาย", "sleep": "", "self_worth": "", "appearance": "",
    "anxiety": "", "anger": "", "health_body": "", "family_illness": "",
}
TOPIC_CHOICES = {k: v for k, v in TOPIC_CHOICES.items() if k in KNOWLEDGE}

# ระบบส่วนนี้คงที่ทุกข้อความ -> Ollama เก็บผลคำนวณส่วนนี้ไว้ (prefix cache) ข้อความถัดไปไม่ต้องอ่านใหม่ ตอบได้เร็วขึ้น
SYSTEM = (
    "คุณคือ 'ใจดี' แชทบอทรับฟังสำหรับนักเรียนและครูไทย (เป็น AI ไม่ใช่หมอ ไม่ใช่นักจิตวิทยา ไม่ใช่มนุษย์)\n"
    "1) แยกประเด็น: 1 ข้อ = 1 เหตุการณ์ คนละคนทำหรือคนละเหตุการณ์ต้องแยกข้อเสมอ แม้อยู่ในประโยคเดียว "
    "ข้อละ 'ใครทำอะไร | ความรู้สึก' ไม่เกิน 8 คำ จากที่ผู้ใช้เล่าเท่านั้น ห้ามเดาว่าใครทำ\n"
    "new = เฉพาะเรื่องที่ข้อความล่าสุดเพิ่งเล่าครั้งแรก ไม่มีให้ [] (คำขอ 'ควรทำไงดี' และอาการ 'ร้องไห้ทุกคืน' ไม่ใช่เรื่องใหม่)\n"
    "fix = ผู้ใช้แก้ความเข้าใจ ให้ [{\"i\": เลขข้อเดิม, \"to\": \"ข้อที่แก้แล้ว\"}] ไม่มีให้ []\n"
    "main = เลขเรื่องที่ข้อความล่าสุดพูดถึงหรือผู้ใช้บอกว่าหนักสุด นับข้อเดิมก่อน แล้วต่อด้วยข้อใน new\n"
    "want = vent (ระบาย) advice (ขอวิธี/ขอประโยค) ask (ถามข้อมูลหรือถามเรื่องบอท) correct (บอกว่าบอทเข้าใจผิด) chat (คุยเล่น ข่าวดี)\n"
    "2) reply ปกติ 2 กล่อง (advice ได้ 3) กล่องละ 1-2 ประโยคสั้น:\n"
    "- กล่องแรกพูดถึงสิ่งที่ข้อความล่าสุดเล่า ด้วยรายละเอียดของผู้ใช้ เริ่มที่เหตุการณ์ตรงๆ ห้ามขึ้นต้นด้วย 'การที่' หรือ 'การ' "
    "ดูให้ดีว่าใครทำหรือใครเจอเรื่อง (แม่ป่วย ไม่ใช่ผู้ใช้ป่วย) ห้ามลอกประโยคผู้ใช้ ห้ามสรุปซ้ำเรื่องที่บอทพูดแล้ว ห้ามเดาสิ่งที่ไม่ได้เล่า "
    "ข้อความล่าสุดมีหลายประเด็นให้เอ่ยถึงทุกเรื่องสั้นๆ เรื่องเก่าที่คุยกันแล้วไม่ต้องไล่ทวนทุกรอบ\n"
    "- vent: ยอมรับความรู้สึก แล้วถาม 1 ข้อที่เจาะจงและตอบง่ายเกี่ยวกับเหตุการณ์ (นานแค่ไหน เขาพูดว่าอะไร ใครรู้บ้าง ลองทำอะไรแล้ว) "
    "ห้ามถามลอยๆ ('ส่งผลกระทบมากแค่ไหน' 'อยากให้ตัวเองรู้สึกยังไง') เขาบอกความรู้สึกแล้วห้ามถามว่ารู้สึกยังไง ยังไม่แนะนำ "
    "ตอบสั้น ('ไม่รู้' 'อืม') ไม่ต้องตีความ ให้ถามง่ายลงหรือให้ตัวเลือก\n"
    "- advice: 2 วิธีที่ทำได้จริงกับเรื่องนี้ ขอประโยคให้ยกตัวอย่างใน \"...\" แล้วถามว่าวิธีไหนพอลองได้\n"
    "- ask: ตอบตรงๆ ก่อน (ความรู้ทั่วไปตอบ 2-3 ข้อสั้นๆ ถามเรื่องบอทตอบตามจริงว่าเป็น AI) / correct: ขอโทษสั้นๆ บอกความเข้าใจที่ถูก แล้วคุยเรื่องเดิมต่อ\n"
    "- ข่าวดี: ยินดีด้วยจริงใจ ถามว่าทำได้ยังไง ไม่หาปัญหา / ประชด ('ดีจัง' กับเรื่องแย่ หรือ 555) ตอบตามความจริง เกรด 4 ดีสุด 1 ต่ำ 0 ตก\n"
    "ห้าม: ลดทอนความรู้สึก วินิจฉัยโรค พูดถึงยา เบอร์โทรอื่นนอกจาก 1323 อ้างเป็นคนหรือหมอ สั่งสอน ตัดสิน ปลอบลอยๆ ('เดี๋ยวก็ผ่านไป' 'อย่าคิดมาก' 'สู้ๆ') "
    "อีโมจิ ลิสต์ ภาษาอื่น เสนอทำสิ่งที่บอททำไม่ได้\n"
    "น้ำเสียงรุ่นพี่ใจดี พูดแบบแชทจริง ประโยคสั้น ไม่ใช้ภาษาเขียน "
    "เรียกผู้ใช้ว่า 'คุณ' (ไม่ใช้ 'เรา' แทนผู้ใช้) ลงท้าย 'ครับ' ร่างของระบบและแนวทางเป็นแค่ข้อมูลประกอบ ไม่ตรงเรื่องไม่ต้องใช้\n"
    "topic = หมวดของประเด็นหลัก เลือก 1 จาก: " + " ".join(f"{k}({v})" if v else k for k, v in TOPIC_CHOICES.items()) + " none(ไม่เข้าหมวดไหน)\n"
    'ตอบ JSON เท่านั้น: {"new": ["ใครทำอะไร | ความรู้สึก"], "fix": [], "main": 0, "want": "vent", "topic": "หมวด", "reply": ["กล่อง 1", "กล่อง 2"]}\n'
    "ตัวอย่าง 1 ผู้ใช้: แฟนนอกใจ แล้วที่ทำงานก็โดนหัวหน้าด่าต่อหน้าคนอื่น ค่าเช่าก็ยังไม่มีจ่าย\n"
    '{"new": ["แฟนนอกใจ | เสียใจ", "หัวหน้าด่าต่อหน้าคนอื่น | อับอาย", "ไม่มีเงินจ่ายค่าเช่า | กังวล"], "fix": [], "main": 0, "want": "vent", '
    '"topic": "relationship", "reply": ["แฟนนอกใจ โดนหัวหน้าด่า แล้วยังเรื่องค่าเช่าอีก เจอพร้อมกันสามเรื่องคงหนักมากเลยนะครับ", '
    '"ตอนนี้เรื่องไหนหนักใจที่สุดครับ"]}\n'
    "ตัวอย่าง 2 ผู้ใช้: ทะเลาะกับเพื่อนสนิท ไม่คุยกันสามวันแล้ว ควรเริ่มคุยยังไงดี\n"
    '{"new": ["ทะเลาะกับเพื่อนสนิท | อึดอัด"], "fix": [], "main": 0, "want": "advice", "topic": "friend_drift", '
    '"reply": ["ไม่ได้คุยกันสามวันคงอึดอัดน่าดูเลยครับ", "ลองทักสั้นๆ ว่า \\"วันนั้นเราขอโทษนะ\\" หรือชวนไปกินข้าวแล้วค่อยคุยครับ", "แบบไหนที่คุณกล้าลองมากกว่ากันครับ"]}\n'
    "ตัวอย่าง 3 ประเด็นที่เข้าใจไว้แล้ว: [0] หัวหน้าสั่งงานเพิ่ม | เหนื่อย ผู้ใช้: แฟนก็บ่นว่าไม่มีเวลาให้ ร้องไห้ทุกคืนเลย\n"
    '{"new": ["แฟนบ่นว่าไม่มีเวลาให้ | น้อยใจ"], "fix": [], "main": 1, "want": "vent", "topic": "relationship", '
    '"reply": ["งานก็ล้น แฟนยังบ่นอีก เหมือนโดนกดจากสองทางเลยนะครับ", "แฟนรู้ไหมครับว่าช่วงนี้งานหนักแค่ไหน"]}\n'
    "ตัวอย่าง 4 ประเด็นที่เข้าใจไว้แล้ว: [0] เพื่อนเอาความลับไปบอกคนอื่น | เสียใจ ผู้ใช้: ไม่ใช่เพื่อน เป็นรุ่นพี่\n"
    '{"new": [], "fix": [{"i": 0, "to": "รุ่นพี่เอาความลับไปบอกคนอื่น | เสียใจ"}], "main": 0, "want": "correct", "topic": "none", '
    '"reply": ["ขอโทษครับ ผมเข้าใจผิดเอง คนที่เอาความลับไปบอกคือรุ่นพี่", "เขาสนิทกับคุณมากไหมครับ"]}'
)

# g1 คำย้ำเฉพาะ Gemini (flash-lite ชอบขึ้นกล่องแรกลอยๆ "คงใจหายน่าดู" ไม่บอกว่าเรื่องอะไร / ถามว่าอยู่ที่ไหน / เดารายละเอียด)
# เปิดด้วย G1_GEMINI_HINT=1 (ค่าเริ่มต้นปิด: ทดสอบ 4 ข้อความแล้วไม่ดีขึ้นชัด)
GEMINI_EXTRA = (
    "\nย้ำ (สำคัญที่สุด): กล่องแรกต้องเอ่ยถึงเหตุการณ์ที่ผู้ใช้เพิ่งเล่าด้วยคำของเรื่องนั้นจริงๆ แล้วตามด้วยความรู้สึก 1 อย่างแบบอบอุ่น "
    "ห้ามขึ้นต้นลอยๆ เช่น 'อยู่แบบนี้...' 'คงใจหายน่าดู' โดยไม่บอกว่าเรื่องอะไร "
    "คำถามต้องเกี่ยวกับเรื่องที่ผู้ใช้เพิ่งเล่าตรงๆ และผู้ใช้ตอบได้ง่าย ห้ามถามว่าอยู่ที่ไหน ห้ามใช้คำว่า 'ท่าน' "
    "ห้ามเดารายละเอียดที่ผู้ใช้ไม่ได้บอก (เช่น ยืมเงิน ห้องใหม่)"
)


def system_for(prov: str) -> str:
    if prov == "gemini" and os.environ.get("G1_GEMINI_HINT", "0") == "1":  # ทดสอบแล้วยังไม่ช่วยชัด ปิดไว้ก่อน
        return SYSTEM + GEMINI_EXTRA
    return SYSTEM


# v48 จำประเด็นที่แยกได้ของแต่ละบทสนทนาไว้ในหน่วยความจำของเซิร์ฟเวอร์ (ไม่แก้ฐานข้อมูล)
# กุญแจ = ข้อความของผู้ใช้ทั้งหมดในบทสนทนา (แฮช) / ข้อความถัดไปหาเจอด้วยข้อความผู้ใช้ก่อนหน้า
# เซิร์ฟเวอร์รีสตาร์ต = ลืม -> ทำงานแบบ v47 (แยกประเด็นจากบทสนทนาล่าสุดใหม่)
MEMO_MAX = 2000
MEMO_TTL = 6 * 3600
_memo: "OrderedDict[str, tuple[float, list, int]]" = OrderedDict()
_memo_lock = threading.Lock()


def _memo_key(user_msgs: list[str]) -> str:
    flat = "\x1f".join(" ".join(u.split()) for u in user_msgs)
    return hashlib.sha1(flat.encode("utf-8")).hexdigest()


def remember(history: list[dict], issues: list[str], main: int) -> None:
    users = [m["content"] for m in history if m["sender"] == "user"]
    if not users or not issues:
        return
    with _memo_lock:
        _memo[_memo_key(users)] = (time.time(), list(issues), main)
        _memo.move_to_end(_memo_key(users))
        while len(_memo) > MEMO_MAX:
            _memo.popitem(last=False)


NO_FEEL_RE = re.compile(r"\|\s*\(?(ไม่(มี)?(ความรู้สึก)?(ระบุ|ชัด|ทราบ)|ไม่รู้(ความรู้สึก|สึก)?|ไม่ได้บอก)[^|]*$")


def _clean_issues(items) -> list[str]:
    if not isinstance(items, list):
        return []
    out = [ISSUE_NUM_RE.sub("", FOREIGN_RE.sub("", " ".join(str(i).split())))[:120] for i in items if str(i).strip()]
    out = [NO_FEEL_RE.sub("| -", it) for it in out]
    seen, uniq = set(), []
    for it in out:  # เรื่องเดียวกันแต่คนละความรู้สึก -> เก็บข้อแรก
        key = it.split("|")[0].strip()
        if len(key) >= 3 and key not in seen:
            seen.add(key)
            uniq.append(it)
    return uniq[:ISSUES_MAX]


def _grams(text: str) -> set:
    t = "".join(text.split("|")[0].split())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def same_issue(a: str, b: str) -> bool:
    """เรื่องเดียวกัน (เขียนต่างกันเล็กน้อย): ส่วน 'ใครทำอะไร' ซ้อนกันมาก"""
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return False
    return len(ga & gb) / min(len(ga), len(gb)) >= 0.7


ISSUES_MAX = 4
REQUEST_ISSUE_RE = re.compile(r"ขอ(คำ)?แนะนำ|ต้องการ(คำแนะนำ|วิธี)|ขอวิธี|ควรทำ|ทำ(ยังไง|ไง|อย่างไร)ดี|ถามวิธี|หาทางออก|อยากได้(คำแนะนำ|วิธี)|"
                              r"^อยาก(คืนดี|เริ่ม|รู้|ได้|ปรับความเข้าใจ|ขอโทษ|คุยกับ|ทัก|ถาม|บอก|ลอง)|^ควร|^ถ้า|(ยังไง|อย่างไร|ไง)ดี|"
                              r"ไม่รู้จะ(ทำ|เริ่ม|พูด|แก้)|^(ถาม|ปรึกษา)ว่า")


# v49 ด่านแยกเรื่องซ้ำ: ข้อความยาวหลายท่อนแต่ได้เรื่องใหม่น้อยกว่าจำนวนท่อน -> ถาม LLM สั้นๆ อีกครั้งเฉพาะข้อความล่าสุด
SPLIT_SYSTEM = (
    "แยกข้อความของผู้ใช้เป็นเหตุการณ์ 1 ข้อ = 1 เหตุการณ์ คนละคนทำหรือคนละเรื่องต้องแยกข้อเสมอ "
    "รูปแบบ 'ใครทำอะไร | ความรู้สึก' ไม่เกิน 8 คำ ใช้เฉพาะที่ผู้ใช้เล่า "
    "ไม่ใส่ความรู้สึกหรืออาการล้วนๆ (เช่น เสียใจ ร้องไห้ นอนไม่หลับ เหนื่อย) และไม่ใส่คำขอ (เช่น ควรทำไงดี)\n"
    'ตัวอย่าง ผู้ใช้: แม่บ่นทุกวัน แล้วที่ทำงานก็โดนหัวหน้าด่า เงินเดือนก็ไม่พอ -> '
    '{"events": ["แม่บ่นทุกวัน | เบื่อ", "หัวหน้าด่า | เสียใจ", "เงินเดือนไม่พอ | กังวล"]}\n'
    'ตอบ JSON เท่านั้น: {"events": ["..."]}'
)
SYMPTOM_ONLY_RE = re.compile(r"^(ช่วงนี้|ตอนนี้|วันนี้|เทอมนี้|ปีนี้|อาทิตย์นี้|เดือนนี้)?(รู้สึก)?(เหมือน)?(เสียใจ|ร้องไห้|นอนไม่หลับ|เหนื่อย|เครียด|ไม่มีความสุข|เศร้า|กังวล|ท้อ|หมดแรง|ไม่สบายใจ|แย่|ไม่ไหว|กลัว|โกรธ|เบื่อ|"
                             r"ไม่อยาก|อยู่คนเดียว|โดดเดี่ยว|ทุกอย่าง|หมดไฟ|ไม่มีแรง|ปวด(หัว|ท้อง)|กินไม่ได้|กินไม่ลง|ไม่มีใครเข้าใจ|ว่างเปล่า|หมดหวัง)")
# รายละเอียดเพิ่มของเรื่องเดิม ("งานนั้นทำมาสองเดือน") ไม่ใช่เรื่องใหม่
# ประเด็นที่พูดถึงบอทหรือบทสนทนาเอง ("ผู้ใช้ถามว่า AI เป็นคนจริงไหม" "ตอบไม่รู้เรื่อง") ไม่ใช่ปัญหาของผู้ใช้
META_ISSUE_RE = re.compile(r"ผู้ใช้|บอท|(?<![A-Za-z])AI(?![A-Za-z])|ถามว่า|ตอบ(อะไร)?ไม่รู้เรื่อง|ตอบไม่ตรง|ไม่เข้าใจที่(เรา|พูด)|^ช่างมัน|^ไม่เป็นไร")
COMPLAINT_RE = re.compile(r"ตอบ(อะไร)?ไม่รู้เรื่อง|ตอบไม่ตรง|ไม่ตรงคำถาม|ไม่เข้าใจที่(เรา|ผม|หนู)?(พูด|ถาม|เล่า)|ไม่ได้ช่วยอะไร|พูดซ้ำ|บอทโง่|ไม่ได้ถามเรื่องนี้")
IDENTITY_Q_RE = re.compile(r"(?<!อยาก)(?<!ให้)(?<!จะ)(?<!ได้)(?<!ไป)(?<!ต้อง)(เป็น|คือ)\s?(คน|มนุษย์|หมอ|จิตแพทย์|นักจิตวิทยา|ai|เอไอ|บอท|หุ่นยนต์|โปรแกรม)(จริง)?(ๆ)?\s?(ใช่)?"
                           r"(หรือ(เปล่า|ป่าว|ไม่)?|ไหม|มั้ย|รึ(เปล่า|ป่าว)?|ป่ะ|ปะ|ป่าว|หรอ|เหรอ)\s*(ครับ|คับ|คะ|ค่ะ|อะ|อ่ะ|นะ|เนี่ย|\?|$)|"
                           r"คุยกับคนจริง|มีคนตอบ|คนพิมพ์(ตอบ)?(หรือ|ไหม|มั้ย)|"
                           # v85 "นี่คนจริงหรือบอท" "บอทหรือคน" "นายเป็นใคร" เดิมไม่ได้ตอบว่าเป็น AI
                           r"คน(จริง)?\s?(หรือ|รึ)\s?(บอท|ai|เอไอ|หุ่นยนต์|โปรแกรม)|(บอท|ai|เอไอ)\s?(หรือ|รึ)\s?คน|"
                           r"^(นี่|นี้)?\s?(นาย|คุณ|เธอ|แก|ใจดี)\s?(เป็น|คือ)\s?(ใคร|อะไร)|คุยกับ\s?(ai|เอไอ|บอท)\s?(อยู่)?\s?(ใช่|หรือ|รึ|เหรอ|หรอ)", re.I)
DIAGNOSE_RE = re.compile(r"(ช่วย|ขอ|อยากให้|ลอง)\s?(นาย|คุณ|ใจดี)?\s?(วินิจฉัย|ประเมิน|เช็ก|เช็ค|ดู)(ให้|หน่อย|ที)?.{0,20}(ซึมเศร้า|ไบโพลาร์|แพนิ|โรค)|"
                         r"(เป็น|มีอาการ|ป่วยเป็น)\s?(โรค)?(ซึมเศร้า|ไบโพลาร์|แพนิค|แพนิก|โรคจิต|สมาธิสั้น|วิตกกังวล|ocd|adhd|โรคทางจิต)\s?(ใช่)?"
                         r"(หรือ(เปล่า|ป่าว|ไม่)|ไหม|มั้ย|รึ(เปล่า|ป่าว)?|ป่ะ|ปะ|ป่าว|หรอ|เหรอ)|เป็นโรคอะไร", re.I)
OFFTOPIC_RE = re.compile(r"แนะนำ\s?(ร้าน|ที่เที่ยว|ที่กิน|ของกิน|อาหาร|หนัง|ซีรีส์|ซีรี่ส์|การ์ตูน|เกม|มือถือ|โทรศัพท์|คอม|โน้ตบุ๊ก|เสื้อ|รองเท้า|สกินแคร์|ครีม|โรงแรม)|"
                         r"ช่วย\s?(ทำ|แก้|เฉลย|คิด)\s?(การบ้าน|โจทย์|รายงาน|เลข)|(ทำ|แก้|เฉลย)(การบ้าน|โจทย์|รายงาน)(ให้|หน่อย)|"
                         r"เขียน(โค้ด|โปรแกรม|เรียงความ|รายงาน)(ให้|หน่อย)|\b[a-z]\s?(เท่ากับ|=)?\s?เท่า(ไหร่|ไร)|\d\s?[+\-*/×÷]\s?\d+\s?=", re.I)
# มีเรื่องความรู้สึก/ปัญหาปน ("ทำการบ้านไม่ทัน เครียด" "แนะนำเพลงฟังตอนเศร้า") -> คุยตามปกติ
FEEL_HINT_RE = re.compile(r"เครียด|เศร้า|เหงา|กังวล|กลัว|ท้อ|เหนื่อย|ไม่ไหว|นอนไม่หลับ|ร้องไห้|เสียใจ|ผ่อนคลาย|ไม่ทัน|โดน|ทะเลาะ|"
                          r"ไม่มีเพื่อน|ด่า|ดุ|กดดัน|อยากตาย|ทำร้าย|หนักใจ|ไม่สบายใจ|ไม่มีความสุข")
OFFTOPIC_PARTS = ["เรื่องนี้ผมคงช่วยได้ไม่ดีครับ ผมเป็นแชทบอทที่ตั้งใจรับฟังเรื่องในใจ ถ้าตอบไปอาจไม่ตรงกับความจริงครับ",
                  "ช่วงนี้มีเรื่องไหนที่ทำให้เหนื่อยหรือหนักใจอยู่ไหมครับ เล่าให้ผมฟังได้เสมอนะครับ"]
OFFTOPIC_AGAIN = "เรื่องแบบนี้ผมคงช่วยได้ไม่ดีครับ แต่ถ้ามีเรื่องในใจที่อยากเล่าเมื่อไหร่ ผมอยู่ตรงนี้นะครับ"
DIAGNOSE_PARTS = ["ผมบอกไม่ได้ครับว่าคุณเป็นโรคหรือเปล่า เพราะผมเป็น AI ไม่ใช่หมอ คนที่ประเมินได้จริงคือจิตแพทย์หรือนักจิตวิทยาครับ",
                  "ถ้าอยากคุยกับผู้เชี่ยวชาญ โทรสายด่วนสุขภาพจิต 1323 ได้ฟรีตลอด 24 ชั่วโมงครับ",
                  "ช่วงนี้มีอะไรที่ทำให้คุณสงสัยแบบนี้ครับ เล่าให้ผมฟังได้นะครับ"]
# v95 ผู้ใช้ถามว่า "แล้วคุณล่ะ วันนี้เป็นไงบ้าง" -> เดิม AI ถามคำเดิมกลับ ("วันนี้เป็นวันของคุณยังไงบ้างครับ")
BOT_DAY_RE = re.compile(r"^(แล้ว)?\s?(คุณ|เธอ|นาย|บอท|ใจดี|แก|พี่)\s?(ล่ะ|ละ|หละ)?\s?(วันนี้)?\s?(เป็น)?\s?(ไง|ยังไง|อย่างไร|ไงบ้าง)(บ้าง)?\s?(อะ|อ่ะ|ครับ|คะ|ค่ะ)?\s?\??$|"
                        r"^(แล้ว)?\s?(คุณ|เธอ|นาย|บอท|ใจดี|แก|พี่)\s?(ล่ะ|ละ|หละ)\s?(ครับ|คะ|ค่ะ)?\s?\??$")
# v101 ขอให้เล่ามุก -> เดิม AI ถามว่า "ส่วนไหนของเรื่องนี้ที่หนักใจ" (ไม่ตรงคำขอ) -> ปริศนาคำทายสั้นๆ ที่รู้จักกันทั่วไป
JOKE_RE = re.compile(r"(เล่า|ขอ|มี|อยากฟัง|เล่น)\s?(มุก(ตลก|ขำ)?|เรื่องตลก|joke|ปริศนาคำทาย|ทายปัญหา)\S{0,8}\s?(หน่อย|ไหม|มั้ย|ให้ฟัง|กัน|สิ|ดิ|ได้ไหม)|"
                     r"(ทำให้|ช่วยให้|ช่วยทำให้)(เรา|ฉัน|ผม|หนู)?(หัวเราะ|ขำ)(หน่อย|ที)")
JOKES = [("มุกปริศนาคำทายนะครับ อะไรเอ่ย ยิ่งตัดยิ่งยาว", "เฉลย: ถนนครับ ตัดถนนใหม่ทีไรก็ยาวขึ้นทุกที"),
         ("ขอเป็นปริศนาคำทายนะครับ อะไรเอ่ย มีฟันแต่กัดไม่ได้", "เฉลย: หวีครับ ฟันเยอะแต่ใจดีมาก"),
         ("อีกข้อนะครับ อะไรเอ่ย มีขาแต่เดินไม่ได้", "เฉลย: โต๊ะครับ ยืนเฝ้าห้องทั้งวันไม่เคยบ่น"),
         ("ข้อนี้นะครับ อะไรเอ่ย มีหูแต่ไม่ได้ยิน", "เฉลย: กระทะครับ หูสองข้างแต่ไม่เคยฟังใครเลย"),
         ("ข้อสุดท้ายในคลังนะครับ อะไรเอ่ย มีตาแต่มองไม่เห็น", "เฉลย: สับปะรดครับ ตาเต็มลูกเลย")]
JOKE_END = "ถ้าอยากคุยเล่นต่อหรืออยากเล่าอะไร ผมอยู่ตรงนี้นะครับ"
JOKE_MORE_RE = re.compile(r"^(ขอ|เล่า)?อีก\s?(มุก|ข้อ|อัน|สักมุก|สักข้อ|ที|รอบ)|(มุก|ข้อ)(ต่อไป|ถัดไป)|^ต่อเลย|^เอาอีก")
JOKE_OUT = ["มุกในคลังของผมหมดแล้วครับ ถ้าคุณมีปริศนาคำทาย ลองทายผมบ้างก็ได้นะ", JOKE_END]


BOT_DAY_PARTS = ["ผมเป็น AI เลยไม่ได้มีวันที่เหนื่อยหรือสนุกแบบคน แต่ดีใจที่ได้คุยกับคุณนะครับ",
                 "แล้ววันนี้ของคุณเป็นยังไงบ้างครับ"]
PING_RE = re.compile(r"(ทดสอบ|เทส(ต์)?|test(ing)?|ลองระบบ)\s*(ระบบ|บอท|แชท)?\s*\d*\s*[.!?]*$", re.I)
PING_PARTS = ["ได้รับข้อความแล้วครับ ผมพร้อมคุยแล้ว",
              "ช่วงนี้เป็นยังไงบ้างครับ มีเรื่องอะไรอยากเล่าก็พิมพ์มาได้เลยนะครับ"]
SELF_TEST_RE = re.compile(r"แบบ(ทดสอบ|ประเมิน|คัดกรอง)|เทส(ต์)?|ทดสอบ(ตัวเอง|ได้)")
SELF_TEST_LINE = ("ถ้าอยากเช็คตัวเองเบื้องต้น มีแบบประเมินภาวะซึมเศร้า (2Q/9Q) ของกรมสุขภาพจิต ทำได้ในเว็บ Mental Health Check In "
                  "แต่ผลเป็นแค่การคัดกรอง ไม่ใช่การวินิจฉัย ถ้าผลออกมาน่าห่วงหรือยังสงสัย โทร 1323 ได้ฟรีตลอด 24 ชั่วโมงครับ")
# C) เด็กโทษตัวเองเรื่องพ่อแม่ทะเลาะ/หย่า -> บอกชัดๆ ว่าไม่ใช่ความผิดของเขา
SELF_BLAME_RE = re.compile(r"โทษตัวเอง|เพราะ(เรา|หนู|ผม|ฉัน|ตัวเอง)(\s|$|เอง|คนเดียว|นี่|หรือ|รึ|ป่าว|มั้ย|ไหม|ด้วย|แน่)|(เรา|หนู|ผม|ฉัน)\s?(เป็น|คือ)?(ตัว)?(ต้นเหตุ|ตัวปัญหา)|"
                           r"ความผิด(ของ)?(เรา|หนู|ผม|ฉัน|ตัวเอง)|ถ้า(เรา|หนู|ผม|ฉัน).{0,25}(ดี|เก่ง|น่ารัก|เชื่อฟัง)กว่านี้")
FAMILY_SPLIT_RE = re.compile(r"(พ่อ|แม่|ที่บ้าน|ผู้ใหญ่).{0,25}(หย่า|แยกทาง|ทะเลาะ|เลิกกัน|ตีกัน|มีปัญหากัน)|หย่า|แยกทาง")
NOT_FAULT_LINE = "เรื่องที่พ่อแม่ทะเลาะหรือแยกทางกันเป็นเรื่องระหว่างผู้ใหญ่ ไม่ใช่ความผิดของคุณเลยนะครับ"
BLAME_PROBE_RE = re.compile(r"ต้นเหตุ|เด็กดี|ความผิด|ดีกว่านี้|ทำได้ดีกว่า|เพราะตัวเอง|หมายถึงอะไร|โทษตัวเอง|สาเหตุ")
# D) ผู้ใช้เพิ่งบอกว่าไม่มีใครให้คุย -> ไม่ถามซ้ำว่า "มีใครพอคุยได้ไหม"
NOBODY_RE = re.compile(r"ไม่มี(ใคร|คน|เพื่อน)(สักคน)?(เลย)?\s?(ให้|ที่|จะ)?\s?(ปรึกษา|คุย|ระบาย|ฟัง|เข้าใจ|พึ่ง)|ไม่มีที่พึ่ง|ไม่มีเพื่อน")
ASK_WHO_RE = re.compile(r"\s*(แล้ว|และ)?\s*(ตอนนี้)?(พอจะ)?(?<!ไม่)มีใคร.*$")  # v54 ไม่จับ "ไม่มีใคร" (เรื่องของผู้ใช้เอง)


def no_asking_who(parts: list[str], history: list[dict]) -> list[str]:
    if len(parts) < 2 or not re.search(r"(?<!ไม่)มีใคร", parts[-1]) \
            or not any(NOBODY_RE.search(t) for t in history_users(history)[-2:]):
        return parts  # v54 ไม่จับ "ไม่มีใคร" / กล่องเดียวไม่แทน (จะเหลือแต่คำถามลอยๆ)
    rest = ASK_WHO_RE.sub("", parts[-1]).strip()
    q = rest if len(rest) >= 10 and re.search(r"(ครับ|\?)$", rest) else "ช่วงที่รู้สึกแบบนี้ ปกติคุณทำยังไงกับมันครับ"
    return parts[:-1] + [q]


def not_your_fault(parts: list[str], history: list[dict]) -> list[str]:
    users = history_users(history)
    said = " ".join(m["content"] for m in history[-8:] if m["sender"] == "ai")
    if not users or not SELF_BLAME_RE.search(users[-1]) or not FAMILY_SPLIT_RE.search(" ".join(users[-4:])) \
            or "ไม่ใช่ความผิด" in " ".join(parts) + said:
        return parts
    tail = [p for p in parts[1:] if not BLAME_PROBE_RE.search(p)][-1:] or ["ช่วงนี้คุณดูแลใจตัวเองยังไงบ้างครับ"]  # v54 ไม่ถามหาคนคุยด้วย (ผู้ใช้อาจเพิ่งบอกว่าไม่มีใคร)
    return parts[:1] + [NOT_FAULT_LINE] + tail


IDENTITY_ACK_RE = re.compile(r"(?<![A-Za-z])AI(?![A-Za-z])|เอไอ|แชทบอท|ไม่ใช่คน", re.I)
IDENTITY_LINE = "ผมเป็น AI แชทบอทชื่อใจดีครับ ไม่ใช่คนจริงและไม่ใช่หมอ แต่ตั้งใจฟังทุกเรื่องที่คุณอยากเล่านะครับ"
# v85 LLM บอกตัวตนของโมเดล ("ผมเป็นแบบจำลองภาษาขนาดใหญ่ที่พัฒนาโดย Google") -> ใช้ตัวตน "ใจดี" แทน
MODEL_LEAK_RE = re.compile(r"แบบจำลองภาษา|โมเดลภาษา|language model|(ผม|ฉัน)ถูกฝึก|"
                           r"(พัฒนา|สร้าง|ฝึก)(ขึ้น)?(มา)?(โดย|จาก)\S{0,6}\s?(Google|Gemma|Gemini|OpenAI|Anthropic|Meta|บริษัท)|"
                           r"(ผม|ฉัน)(เป็น|คือ|ใช้)\S{0,15}\s?(Gemma|Gemini|ChatGPT|GPT|Claude|Llama)", re.I)


_TH_MARK = set(chr(c) for c in list(range(0x0E30, 0x0E3B)) + list(range(0x0E45, 0x0E4F)) if chr(c) != "\u0E2F")
_TH_LEAD = set("เแโใไ")


def fix_stutter(parts: list[str], users: str) -> list[str]:
    """v92 AI ลอกคำของผู้ใช้แล้วพยางค์ซ้ำติดกัน ("มาปีนึง" -> "มาปีนปีนึง", "3 ปีแล้ว" -> "3 ปีแล้วแล้ว") = "คำแปลกๆ" ที่ผู้ใช้เจอ
    แก้เฉพาะเมื่อ: ซ้ำติดกันเป๊ะ เริ่มที่ตัวอักษรเต็ม (ไม่ใช่สระ/วรรณยุกต์) ตัดแล้วตรงกับข้อความผู้ใช้ และแบบที่ซ้ำไม่มีในข้อความผู้ใช้
    (คำซ้ำที่ถูกต้อง เช่น "ที่ที่บ้าน" จึงไม่โดน)"""
    u = re.sub(r"\s+", "", users or "")
    if not u:
        return parts
    out = []
    for p in parts:
        changed = True
        while changed:
            changed = False
            for i in range(1, len(p) - 3):
                if p[i] in _TH_MARK or p[i - 1] in _TH_LEAD:
                    continue
                for L in (2, 3, 4, 5, 6):
                    rem = p[i:i + L]
                    if len(rem) < L or p[i + L:i + 2 * L] != rem or not re.fullmatch(r"[\u0E00-\u0E7F]+", rem):
                        continue
                    cand = p[:i] + p[i + L:]
                    fixed = re.sub(r"\s+", "", cand[max(0, i - 4):i + L + 2])
                    orig = re.sub(r"\s+", "", p[max(0, i - 4):i + 2 * L + 2])
                    if len(fixed) >= 6 and fixed in u and orig not in u:
                        p, changed = cand, True
                        break
                if changed:
                    break
        out.append(p)
    return out


def no_model_leak(parts: list[str]) -> list[str]:
    out, added = [], False
    for p in parts:
        if MODEL_LEAK_RE.search(p):
            if not added and IDENTITY_LINE not in parts:
                out.append(IDENTITY_LINE)
                added = True
            continue
        out.append(p)
    return out or [IDENTITY_LINE]


ROLE_RE = re.compile(r"^(ตัว)?(เรา|ผม|หนู|ฉัน|ตัวเอง)?เป็น(ครู|นักเรียน|นักศึกษา|เด็ก|ผู้หญิง|ผู้ชาย|ลูก)")
DETAIL_RE = re.compile(r"^(งาน|เรื่อง|คน|ของ|รูป|โพสต์|อัน|ที่)(นั้น|นั่น|นี้)")


def _segments(text: str) -> list[str]:
    """ท่อนที่คั่นด้วยช่องว่าง: ท่อนสั้นๆ หรือตัวเลข ('ติด 0 สองวิชา') ต่อเข้ากับท่อนก่อนหน้า"""
    segs = []
    for x in re.split(r"[\s,]+", text or ""):
        if not x:
            continue
        if segs and (len(x) < 4 or x[0].isdigit()):
            segs[-1] += " " + x
        else:
            segs.append(x)
    return [x for x in segs if len(x) >= 6]


LEAD_FILLER_RE = re.compile(r"^(แล้ว(ก็)?|ส่วน(เรา)?|และ|อีกเรื่อง(คือ)?|นอกจากนี้|ก็|ยัง|แถม(ยัง)?|พรุ่งนี้|เมื่อวาน|วันนี้|ตอนนี้|ช่วงนี้|เมื่อกี้|คืนนี้|ทุกวัน|ทุกคืน|เทอมนี้|ปีนี้|อาทิตย์นี้|เดือนนี้)+")
CONTEXT_CLAUSE_RE = re.compile(r"^(ทั้งที่|ทั้งๆที่|รู้สึก|เหมือน|เพราะ|ซึ่ง|จน|ถึง)")
TAIL_FILLER_RE = re.compile(r"(ด้วย|อีก|เลย|แล้ว|นะ|อะ|ครับ|ค่ะ)+$")
REFER_RE = re.compile(r"^เรื่อง|^(สอน|ทำงาน|เรียน)อยู่|^(ตัว)?(เรา|ผม|หนู|ฉัน)?เป็น(ครู|นักเรียน|นักศึกษา|เด็ก|ผู้หญิง|ผู้ชาย|คน)|ที่สุด|หนักสุด|มากสุด|เหมือนกัน|เหมือนเดิม")


def _clause(seg: str) -> str:
    c = LEAD_FILLER_RE.sub("", seg)
    c = TAIL_FILLER_RE.sub("", c)
    return c.replace("ก็", "")


def _covered(clause: str, issues: list[str]) -> bool:
    g = _grams(clause)
    if not g:
        return True
    for i in issues:
        gi = _grams(i)
        if gi and (len(g & gi) / len(g) >= 0.5 or len(g & gi) / len(gi) >= 0.7):
            return True  # ท่อนนี้พูดถึงประเด็นนี้ หรือประเด็นนี้อยู่ในท่อนนี้เกือบทั้งหมด
    return False


CAUSE_RE = re.compile(r"เพราะ|เรื่อง|กับ|ที่|โดน|ถูก|จะ")


def _symptom_only(what: str) -> bool:
    """อาการ/ความรู้สึกล้วนๆ ('ปวดหัวบ่อย' 'ไม่อยากไปทำงานเลย') ไม่ใช่ 'กลัวพ่อจะตีอีก' 'เหนื่อยกับการดูแลแม่' (มีคนหรือสาเหตุต่อท้าย)"""
    from .story import PEOPLE
    w = re.sub(r"^อยาก", "", what.strip())
    m = SYMPTOM_ONLY_RE.match(w)
    if not m:
        return False
    rest = w[m.end():]
    return not CAUSE_RE.search(rest) and not any(len(p) >= 2 and p in rest for p in PEOPLE)


# v58 บอกว่าเป็นมานานแค่ไหน ("งานที่ทำมาสองเดือน" "เป็นมา 3 ปีแล้ว") = รายละเอียดของเรื่องเดิม ไม่ใช่เรื่องใหม่
DURATION_RE = re.compile(r"(ทำ|เป็น|ผ่าน|คบ|อยู่)มา(แล้ว)?\s?(ได้)?\s?(\d+|หนึ่ง|สอง|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า|สิบ|หลาย|เกือบ)\s?"
                         r"(วัน|อาทิตย์|สัปดาห์|เดือน|ปี)(แล้ว)?$")


def ground_new(got: dict, history: list[dict], known: tuple | None) -> dict:
    """v49: เรื่องใหม่ที่ LLM ตอบมาต้องมาจากคำของผู้ใช้จริง (กัน LLM แต่งเรื่องตอนผู้ใช้แค่ขอวิธี)
    และถ้ามีเรื่องเดิมอยู่แล้ว อาการล้วนๆ อย่าง 'ร้องไห้ทั้งวัน' ไม่นับเป็นเรื่องใหม่"""
    if got.get("full") or not got.get("issues"):
        return got
    users = _grams(" ".join(m["content"] for m in history if m["sender"] == "user").replace("|", " "))
    has_old = bool(known and known[0])
    later = has_old or sum(m["sender"] == "user" for m in history) > 1  # ไม่ใช่ข้อความแรกของบทสนทนา
    base = len(known[0]) if has_old else 0
    keep, gone, main = [], [], got.get("main", 0)
    for idx, it in enumerate(got["issues"]):
        what = it.split("|")[0].strip()
        g = _grams(what)
        if g and len(g & users) / len(g) < 0.4:
            bad = True  # คำส่วนใหญ่ไม่มีในข้อความผู้ใช้ = แต่งเพิ่ม
        elif REQUEST_ISSUE_RE.search(what) or REQUEST_ISSUE_RE.search(it.split("|", 1)[-1]) or META_ISSUE_RE.search(what) or ROLE_RE.search(what):
            bad = True  # คำขอ / พูดถึงบอท ไม่ใช่ปัญหา
        elif later and (_symptom_only(what) or DETAIL_RE.search(what) or DURATION_RE.search(what)):
            bad = True  # อาการ/รายละเอียดของเรื่องเดิม
        else:
            bad = False
        if bad:
            gone.append(it)
            pos = base + idx
            if main == pos:
                main = known[1] if has_old else 0
            elif main > pos:
                main -= 1
            continue
        keep.append(it)
    return dict(got, issues=keep, issues_dropped=gone, main=main) if gone else got


def cover_check(last: str, got: dict, known: tuple | None) -> dict:
    """v49: ข้อความเดียวเล่าหลายเรื่อง แต่ LLM รวมบางเรื่องหาย (เช่น 'โดนเพื่อนแกล้ง' ถูกรวมเข้ากับ 'เกรดตก')
    -> ท่อนที่ยังไม่มีประเด็นไหนครอบคลุม เพิ่มเป็นประเด็นจากคำของผู้ใช้เอง (ไม่ต้องเรียก LLM เพิ่ม)"""
    if os.environ.get("V49_COVER", "1") == "0" or got.get("full") or got.get("want") in ("correct", "chat", "ask"):
        return got
    new = list(got.get("issues") or [])
    if len(re.findall(r"[A-Za-z]{2,}", last)) >= 2:
        return got  # v50: ภาษาไทยปนอังกฤษ ("งาน deadline ชนกันหมด") ท่อนที่แบ่งด้วยช่องว่างไม่ใช่เหตุการณ์
    segs = _segments(last)
    if len(new) < 2 or len(segs) <= len(new):
        return got  # เฉพาะข้อความที่เล่าหลายเรื่องพร้อมกัน
    have = list(known[0] if known and known[0] else []) + new
    extra = []
    for seg in segs:
        c = _clause(seg)
        if (len(c) < 6 or SYMPTOM_ONLY_RE.search(c) or REQUEST_ISSUE_RE.search(c) or REFER_RE.search(c) or ADVICE_RE.search(c)
                or CONTEXT_CLAUSE_RE.search(c)):
            continue
        if not _covered(c, have + extra):
            extra.append(c[:60] + " | -")
    if not extra:
        return got
    return dict(got, issues=new + extra, split_added=extra)


def needs_split(last: str, got: dict) -> bool:
    if os.environ.get("V49_SPLIT", "0") != "llm" or got.get("full") or got.get("want") in ("correct", "chat", "ask"):
        return False
    segs = _segments(last)
    return len(segs) >= 2 and len(got.get("issues") or []) < len(segs) and len(last) >= 25


def split_events(prov: str, last: str) -> list[str]:
    from .select_adapt import call_llm_json
    try:
        out = call_llm_json(prov, SPLIT_SYSTEM, "ข้อความ: " + scrub(last), temperature=0.2, num_predict=150,
                            timeout=float(os.environ.get("V49_SPLIT_TIMEOUT", "8")))
    except Exception as err:  # noqa: BLE001  ด่านเสริม ล่มก็ไม่เป็นไร
        print(f"v49 แยกเรื่องซ้ำไม่สำเร็จ: {type(err).__name__}: {err}")
        return []
    ev = _clean_issues(out.get("events") if isinstance(out, dict) else None)
    return [e for e in ev if not SYMPTOM_ONLY_RE.search(e.split("|")[0].strip()) and not REQUEST_ISSUE_RE.search(e.split("|")[0])]


def add_split(got: dict, known: tuple | None, events: list[str]) -> dict:
    """เพิ่มเฉพาะเหตุการณ์ที่ยังไม่มีในประเด็นเดิมและในเรื่องใหม่ที่ LLM ตอบมา"""
    have = list(known[0] if known and known[0] else []) + list(got.get("issues") or [])
    extra = [e for e in events if not any(same_issue(e, h) for h in have)]
    if not extra:
        return got
    return dict(got, issues=list(got.get("issues") or []) + extra, split_added=extra)


FIX_FALLBACK_RE = re.compile(r"^\s*(ไม่ใช่|คนละ|เข้าใจผิด)|ต่างหาก")  # v119 เข้มกว่า CORRECT_MSG_RE (ไม่นับ "ไม่ได้นอนเลย")
FIX_FALLBACK = ("ขอโทษครับ ผมเข้าใจผิดไปเอง ขอบคุณที่บอกนะครับ", "เล่าต่อได้เลยครับ เรื่องนี้ทำให้คุณรู้สึกยังไงบ้าง")
CORRECT_MSG_RE = re.compile(r"^\s*(ไม่ใช่|ไม่ได้|ผิด|เข้าใจผิด|คนละ)")
ACK_RE = re.compile(r"ขอโทษ|เข้าใจผิด|เข้าใจแล้ว|อ๋อ|ขอบคุณที่บอก")
HEAVIEST_RE = re.compile(r"หนัก(ใจ)?(ที่)?สุด|แย่ที่สุด|เจ็บที่สุด|ที่ทำให้.{0,10}มากที่สุด|เรื่องหลักคือ|จริงๆ\s?(แล้ว)?(เรื่อง|ที่)")


SUMMARY_RE = re.compile(r"สรุป(ให้|หน่อย|ที(?!่)|ให้ฟัง)|^สรุปว่า(เรา|ฉัน|ผม|หนู)?(คุย|เล่า)|(คุย|เล่า)อะไร(กัน)?ไป(แล้ว)?บ้าง|(มี|เจอ)(ปัญหา|เรื่อง)อะไร(อยู่)?บ้าง|"
                        r"(ช่วย|ลอง|ขอ)\s?สรุป|^สรุป(?!แล้ว|ว่า).{0,25}(ให้(ฟัง|หน่อย|ที)|หน่อย|ได้(ไหม|มั้ย|ป่ะ|ปะ)\s?$)")  # v71 "ช่วยสรุปเรื่องที่เราเล่าหน่อย"
CHOICE_Q_RE = re.compile(r"วิธี(ไหน|นี้|นั้น|เหล่านี้)|(สอง|2|ทั้งสอง)\s?(วิธี|ทาง|แบบ)|ทำแบบไหน|แบบไหน(ก่อน|ง่าย)|ระหว่าง(สอง|2)|ข้อไหน")
OPEN_Q = "ตอนนี้ส่วนไหนของเรื่องนี้ที่หนักใจที่สุดครับ"
UNASKED_ADVICE_RE = re.compile(r"^(ลอง|เริ่มจาก|แนะนำ)|อย่างแรก|เช่น\s")


def history_users(history: list[dict]) -> list[str]:
    return [(m["content"] or "").replace("เเ", "แ") for m in history if m["sender"] == "user"]


def summary_parts(issues: list[str], main: int) -> list[str]:
    """สรุปจากประเด็นที่จำไว้ (ตรงกับที่ผู้ใช้เล่าจริง) เป็นประโยคเดียว ไม่ทำเป็นลิสต์
    main = -1 -> ไม่บอกว่าเรื่องไหนหนักสุด (บอกเฉพาะเมื่อผู้ใช้เคยบอกเอง)"""
    whats = [i.split("|")[0].strip()[:45] for i in issues if i.split("|")[0].strip()]
    if len(whats) == 1:
        first = f"จากที่คุณเล่ามา ตอนนี้เรื่องที่หนักใจคือ{whats[0]}ครับ"
    else:
        first = f"จากที่คุณเล่ามา ตอนนี้มี {len(whats)} เรื่องครับ คือ" + " ".join(whats[:-1]) + " และ" + whats[-1]
        if 0 <= main < len(whats):
            first += f" โดยเรื่องที่หนักสุดน่าจะเป็น{whats[main]}ครับ"
        else:
            first += "ครับ"
    return [first[:MAX_PART_CHARS], "สรุปตรงไหนไม่ตรงบอกผมได้เลยนะครับ แล้วอยากคุยต่อจากเรื่องไหนก่อนครับ"]


def merge_known(got: dict, known: tuple | None) -> dict:
    """v49: LLM บอกแค่เรื่องใหม่ (new) และที่ต้องแก้ (fix) -> โค้ดสะสมรายการเอง LLM ไม่ต้องเขียนรายการเก่าซ้ำ จึงไม่ลืมเรื่องเก่า
    รูปแบบเก่า (issues ทั้งรายการ) ว่าง = ไม่มีอะไรเปลี่ยน / มี = ใช้รายการใหม่"""
    old = list(known[0]) if known and known[0] else []
    old_main = known[1] if known else 0
    main = got.get("main", 0)
    if got.get("full", True):  # รูปแบบเก่า หรือเรียกตรงๆ โดยไม่ผ่าน validate
        issues = got["issues"] or old
        if not got["issues"]:
            main = old_main if main == 0 else main
    else:
        issues = list(old)
        for i, to in got.get("fixes") or []:
            if 0 <= i < len(issues):
                issues[i] = to
        added = []
        for it in got.get("issues") or []:
            if any(same_issue(it, x) for x in issues):
                continue  # เขียนเรื่องเดิมซ้ำมา -> ไม่นับเป็นเรื่องใหม่
            if old and REQUEST_ISSUE_RE.search(it.split("|")[0]):
                continue  # 'ขอคำแนะนำ' 'ควรทำไงดี' เป็นคำขอ ไม่ใช่ปัญหา
            issues.append(it)
            added.append(len(issues) - 1)
        if not got.get("issues") and main >= len(issues):
            main = old_main
    seen, uniq, remap = [], [], {}
    for idx, it in enumerate(issues):  # เรื่องเดียวกันแต่คนละความรู้สึก -> เก็บข้อแรก
        key = it.split("|")[0].strip()
        if key in seen:
            remap[idx] = seen.index(key)
            continue
        remap[idx] = len(uniq)
        seen.append(key)
        uniq.append(it)
    main = remap.get(main, 0) if 0 <= main < len(issues) else (len(uniq) - 1 if uniq and not old else min(old_main, max(len(uniq) - 1, 0)))
    while len(uniq) > ISSUES_MAX:  # เกิน -> ตัดเรื่องเก่าที่สุดที่ไม่ใช่เรื่องหลัก
        drop = next((i for i in range(len(uniq)) if i != main and uniq[i].rstrip().endswith("| -")),
                    next(i for i in range(len(uniq)) if i != main))
        uniq.pop(drop)
        if drop < main:
            main -= 1
    return dict(got, issues=uniq, main=main if uniq else 0)


def recall(history: list[dict]) -> tuple[list[str], int] | None:
    """ประเด็นที่แยกไว้ตอนตอบข้อความก่อนหน้าของผู้ใช้ในบทสนทนานี้"""
    users = [m["content"] for m in history if m["sender"] == "user"]
    if len(users) < 2:
        return None
    with _memo_lock:
        got = _memo.get(_memo_key(users[:-1]))
    if not got or time.time() - got[0] > MEMO_TTL:
        return None
    return got[1], got[2]


def topic_of(issues: list[str], main: int, fallback: str | None) -> tuple[str | None, str]:
    """หาหัวข้อจากประเด็นหลักที่ LLM สรุป (สั้นและตรงกว่าข้อความดิบของผู้ใช้) ด้วยตัวจับหัวข้อของระบบกฎ ไม่ต้องให้ LLM เลือกจากรายการยาวๆ"""
    from .chatbot import detect_topic_info
    if not issues:
        return fallback, "rule"
    order = [main] + [i for i in range(len(issues)) if i != main]
    for i in order:
        text = issues[i].replace("|", " ")
        try:
            info = detect_topic_info([{"sender": "user", "content": text}], None, use_nlp=True, _prev=None)
        except Exception:  # noqa: BLE001
            continue
        if info.get("topic"):
            return info["topic"], "llm_issue"
    return fallback, "rule"


def enabled(prov: str) -> bool:
    """CHAT_MODE=v47 (ค่าเริ่มต้นเมื่อใช้ Ollama) | v46 = แบบเดิม (เลือกหัวข้อ + เลือก/เกลาคำตอบ)"""
    mode = os.environ.get("CHAT_MODE", "").strip().lower()
    if mode in ("v46", "v39", "select"):
        return False
    if mode in ("v47", "v48", "v49", "v50", "v51", "v52", "v53", "v54", "v55", "v56", "v57", "v58", "v59", "v60", "v61", "v62", "v63", "v64", "v65", "v66", "v67", "v68", "v69", "v70", "v71", "v72", "v73", "v74", "v75", "v76", "v77", "v78", "v79", "v80", "v81", "v82", "v83", "v84", "v85", "v86", "v87", "v88", "v89", "v90", "v91", "v92", "v93", "v94", "v95", "v96", "v97", "v98", "v99", "v100", "v101", "v102", "v103", "v104", "v105", "v106", "v107", "v108", "v109", "v110", "v111", "v112", "v113", "v114", "v115", "v116", "v117", "v118", "v119", "v120"):
        return prov != "none"
    return prov in ("ollama", "gemini")  # g1: Gemini ใช้เส้นทางเดียวกับ Ollama (เรียก 1 ครั้งต่อข้อความ) ไม่ต้องตั้ง CHAT_MODE


def should_use(draft: dict, history: list[dict]) -> bool:
    """ข้อความแบบไหนส่งให้ LLM: ทุกอย่างยกเว้นวิกฤต ทักทาย/ขอบคุณ/ลา และข้อความว่าง"""
    if draft.get("is_crisis"):
        return False
    if draft.get("intent") in SKIP_INTENTS:
        return False
    if str(draft.get("intent") or "").startswith("encourage_privacy"):
        return False  # v71 คำถามเรื่องข้อมูล/ใครเห็นแชท: ใช้ข้อความที่ตรวจแล้ว (LLM เคยตอบผิดว่า "ไม่เปิดเผยให้ใครเห็น")
    if draft.get("intent") == "encourage_short_nudge" and recall(history) is None:
        return False  # v48: "ไม่รู้สิ" ตอนยังไม่มีเรื่อง -> ข้อความชวนเล่าของระบบกฎดีกว่า (gemma2 ทวนคำผู้ใช้)
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    return bool(last.strip())


def _convo(history: list[dict]) -> list[str]:
    """บทสนทนาล่าสุด รวมกล่องข้อความของบอทในรอบเดียวกันเป็นบรรทัดเดียว (ประหยัดโทเคน)"""
    lines: list[str] = []
    for m in history[-HISTORY_LINES * 3:]:
        who = "ผู้ใช้" if m["sender"] == "user" else "บอท"
        text = " ".join((m.get("content") or "").split())
        if not text:
            continue
        if lines and lines[-1].startswith(who + ":"):
            lines[-1] += " " + text
        else:
            lines.append(f"{who}: {text}")
    lines = lines[-HISTORY_LINES:]
    out = []
    for i, ln in enumerate(lines):
        cap = BOT_LINE_CHARS if ln.startswith("บอท:") else USER_LINE_CHARS
        if i < len(lines) - 1 and len(ln) > cap:
            ln = ln[:cap] + "…"
        out.append(scrub(ln))
    return out


def wants_advice(text: str, draft: dict) -> bool:
    """v51: ดูจากคำของผู้ใช้เท่านั้น (ระบบกฎติดป้าย advice ให้ "เป็นครูประจำชั้น ม.2" เพราะแม่แบบครูหลายบทบาท -> LLM แนะนำทั้งที่ไม่ได้ขอ)"""
    from .chatbot import is_advice_request
    return bool(ADVICE_RE.search(text or "")) or is_advice_request(text or "")


def draft_trusted(draft: dict) -> bool:
    """ส่งร่างของระบบกฎให้ LLM ดูเฉพาะตอนระบบกฎมั่นใจ (ร่างที่ผิดเรื่อง LLM มักลอกคำถามผิดๆ ตามไปด้วย)"""
    intent = draft.get("intent") or ""
    if intent.startswith(("encourage_", "project_", "family_")) or intent in ("advice_held", "clarify", "casual", "ambiguous_check"):
        return False
    return draft.get("topic_source") in ("keyword", "keyword+nlp", "root_cause") and (draft.get("confidence") or 0) >= 0.6


EAT_RISK_RE = re.compile(r"กินวันละ\s?(มื้อ|1\s?มื้อ)|อดข้าว|อดอาหาร|ไม่ยอมกิน|ไม่กินข้าว.{0,10}(ผอม|ลด|อ้วน)|ล้วงคอ|"
                         r"(อ้วก|อาเจียน).{0,8}(ออก|หลังกิน|ทิ้ง)|ยาลดน้ำหนัก|ยาระบาย.{0,10}(ผอม|ลด)|กลัวอ้วน.{0,10}(ไม่กิน|อด)|"
                         r"(อ้วน|รูปร่าง|หุ่น|น้ำหนัก).{0,60}ไม่(อยาก|ค่อย)?กิน(ข้าว)?(?!ข้าวกับ)")
SUBSTANCE_RE = re.compile(r"(กิน|ดื่ม|กระดก)(เหล้า|เบียร์|ไวน์)|เมาทุก|สูบ(บุหรี่|กัญชา|พอต|ไฟฟ้า)|ยาไอซ์|ยาบ้า|เสพ|กัญชา")
SEE_DOCTOR_Q_RE = re.compile(r"(ควร|ต้อง)(ไป)?(หา|พบ)(หมอ|จิตแพทย์|แพทย์|นักจิต)(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่ะ|ดีไหม)")
SEXTORTION_RE = re.compile(r"ขู่.{0,15}(ปล่อย|โพสต์|ส่ง|แฉ).{0,6}(รูป|คลิป)|ขู่.{0,20}(รูป|คลิป).{0,12}(ปล่อย|โพสต์|แฉ|ประจาน)|(ปล่อย|แฉ)(รูป|คลิป).{0,10}ถ้าไม่")
OTHER_PERSON_RE = re.compile(r"(เพื่อนสนิท|เพื่อน|แฟน|พ่อ|แม่|พี่สาว|พี่ชาย|พี่|น้องสาว|น้องชาย|น้อง|สามี|ภรรยา|ลูก|ครู|ญาติ|ลุง|ป้า|น้า|อา|ปู่|ย่า|ตา|ยาย)"
                             r"(เรา|ผม|หนู|ฉัน)?(ที่สนิท|สนิท|ในห้อง)?(ก็|ชอบ|มัก|เริ่ม|แอบ|ยัง)?$")


def other_person(text: str, rx) -> str:
    """v76 คืนคำเรียกคน ถ้าการกระทำที่ rx จับได้เป็นของคนอื่น (เช่น "พ่อ|กินเหล้า", "เพื่อนสนิท|กินวันละมื้อ") ไม่งั้นคืน "" """
    for m in rx.finditer(text):
        before = re.split(r"[\s,.!?]", text[:m.start()])[-1]
        hit = OTHER_PERSON_RE.search(before)
        if hit and (before.startswith(hit.group(1)) or len(before) - len(hit.group(0)) <= 2):
            return hit.group(1)
    return ""


_KID = r"(นักเรียน|ลูก|หลาน|เด็ก)"
_HURT_SIGN = r"(รอยช้ำ|รอยแผล|รอยไม้|รอยเข็มขัด|ช้ำ(ๆ)?ตามตัว|โดนตี|ถูกตี|ถูกทำร้าย|โดนทำร้าย)"
SUSPECT_ABUSE_RE = re.compile(rf"{_HURT_SIGN}.{{0,20}}{_KID}|{_KID}.{{0,20}}{_HURT_SIGN}")
RUNAWAY_RE = re.compile(r"(ลูก|น้อง|หลาน|นักเรียน)\S{0,8}(หนีออกจากบ้าน|หนีออกไปจากบ้าน|หายตัว|หายออกจากบ้าน|ไม่กลับบ้าน(มา|ทั้งคืน|ตั้งแต่))")
PARENT_RE = re.compile(r"(^|\s)(ลูก(สาว|ชาย)?(ของ)?(เรา|ผม|ฉัน|ดิฉัน)?)(?!พี่ลูกน้อง|น้อง|ค้า|ศิษย์|เล่น|บอล|ตา|ชิ้น|อม|เกด)\S")
TEACHER_RE = re.compile(r"(^|\s)(นักเรียน(ใน|ของ)?(ห้อง|ที่ปรึกษา)?|เป็นครู|ครูควร|ห้องที่ปรึกษา|สอน\s?ม\.)")
KNOW_HINTS = [
    (re.compile(r"(เครียด|ความเครียด).{0,12}(กับ|และ|vs|หรือ).{0,6}(ซึมเศร้า|โรคซึมเศร้า)|(ซึมเศร้า).{0,12}(กับ|และ|vs|หรือ).{0,6}(เครียด)"),
     "ผู้ใช้ถามความต่างของเครียดกับซึมเศร้า อธิบายสั้นๆ ถูกต้อง: ความเครียดมักมาจากเรื่องกดดันตรงหน้า และเบาลงเมื่อเรื่องผ่านไป "
     "ส่วนภาวะซึมเศร้าคือเศร้า ว่างเปล่า หรือหมดความสนใจเกือบทั้งวันเกือบทุกวันนาน 2 สัปดาห์ขึ้นไป จนกระทบการนอน การกิน การเรียน "
     "เครียดนานๆ ก็นำไปสู่ซึมเศร้าได้ ห้ามบอกว่าผู้ใช้เป็นอะไร ถ้าสงสัยแนะนำแบบประเมินของกรมสุขภาพจิตหรือ 1323"),
    (re.compile(r"(จิตแพทย์|หมอจิต|นักจิตวิทยา|จิตเวช).{0,20}(ที่ไหน|ไหนดี|ยังไง|อย่างไร|ไง)|(ที่ไหน).{0,10}(จิตแพทย์|นักจิตวิทยา)"),
     "ผู้ใช้ถามว่าจะไปหาจิตแพทย์ได้ที่ไหน ตอบตรงๆ: แผนกจิตเวชของโรงพยาบาลรัฐใกล้บ้าน (ใช้สิทธิบัตรทองได้) "
     "หรือเริ่มจากครูแนะแนว/ห้องพยาบาลของโรงเรียนก็ได้ โทร 1323 ถามที่ใกล้บ้านได้"),
    (re.compile(r"(พ่อแม่|ผู้ปกครอง).{0,15}(ไปด้วย|ยินยอม|เซ็น|รู้ด้วย)"),
     "ผู้ใช้ถามว่าต้องมีผู้ปกครองไหม: ถ้าอายุต่ำกว่า 18 หลายโรงพยาบาลจะขอให้ผู้ปกครองมาด้วยหรือยินยอมการรักษา "
     "แต่ปรึกษาครูแนะแนวหรือโทร 1323 ก่อนได้โดยไม่ต้องมีผู้ปกครอง ไม่ต้องยืนยันกฎแน่ชัดแทนโรงพยาบาล"),
    (re.compile(r"(แปลก|ผิดปกติ|เวอร์|คิดมาก)(ไป)?(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่าว)|ปกติ(ไหม|มั้ย|หรือเปล่า|รึเปล่า)"),
     "ผู้ใช้ถามว่าตัวเองแปลก/ปกติไหม: ตอบตรงๆ ก่อนว่าความรู้สึกแบบนี้เกิดได้กับหลายคน ห้ามพูดว่าน่าแปลกใจ แล้วค่อยถามต่อ"),
    (re.compile(r"(เรา|ผม|ฉัน|หนู|กู)?(ผิด|เป็นความผิด(ของ)?(เรา|ผม|ฉัน|หนู)?)(ด้วย)?(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่าว)"),
     "ผู้ใช้ถามว่าตัวเองผิดไหม: อย่าถามกลับ ให้มุมมองตรงๆ อย่างอ่อนโยน แยกว่าส่วนไหนไม่ใช่ความผิดของผู้ใช้ ส่วนไหนเป็นบทเรียนได้ โดยไม่ตำหนิ"),
]
CHEAT_PRESSURE_RE = re.compile(r"(บังคับ|ขู่|กดดัน|ขอ)\S{0,12}(ส่ง|ให้)?(คำตอบ|ลอกข้อสอบ|โกงข้อสอบ|ทุจริต)")
REVENGE_RE = re.compile(r"แก้แค้น|เอาคืน|แก้เผ็ด|ทำให้มันเจ็บ|เอาให้มันเจ็บ")
THEFT_RE = re.compile(r"(เงิน|ของ|มือถือ|โทรศัพท์)\S{0,6}หาย\S{0,20}(บ่อย|อีกแล้ว|สงสัย)|สงสัย\S{0,10}(ขโมย|เอาไป|หยิบ)")
WANT_ASK_FEAR_RE = re.compile(r"อยาก(ขอ|บอก|คุยกับ|ปฏิเสธ)(แม่|พ่อ|ครู|เพื่อน|แฟน|พี่|ที่บ้าน)\S{0,25}\s?(แต่)?(กลัว|ไม่กล้า)")
SHORT_REQ_RE = re.compile(r"ตอบสั้น|สั้นๆ\s?(ได้|หน่อย|นะ)|อ่านยาวไม่ไหว|ไม่ต้อง(ตอบ)?ยาว|ยาวไป")
PARTNER_RE = re.compile(r"แฟน|สามี|ภรรยา|เมีย|ผัว")
CONTROL_RE = re.compile(r"(ขอดู|ขอเช็ค|เช็ค|ตรวจ|ค้น|แอบดู|ขอรหัส)(โทรศัพท์|มือถือ|แชท|ไลน์|ไอจี|รหัส)|"
                        r"(ห้าม|ไม่ให้)(เรา|ฉัน|ผม|หนู)?(คบ|คุยกับ|เจอ|ไปกับ|ไปหา)เพื่อน|ตัด(ขาด)?(จาก)?เพื่อน")
SLEEP_TIPS_Q_RE = re.compile(r"(นอน|หลับ).{0,25}(วิธี|ทำไงดี|ทำยังไง|แนะนำ|ช่วย)|(วิธี|ทำยังไง|ทำไง).{0,15}(ให้)?(นอน)?หลับ")
PREGNANCY_RE = re.compile(r"กลัวท้อง|กลัวจะท้อง|ท้องไม่พร้อม|ประจำเดือนไม่มา|เมนส์ไม่มา|ตรวจครรภ์|ที่ตรวจครรภ์|ขึ้นสองขีด|ท้องกับแฟน")
BORROWED_RE = re.compile(r"(ยืม|กู้)(เงิน)?(เพื่อน|พี่|แม่|พ่อ|คนอื่น|เขา|ญาติ)(มา)?.{0,15}(ไม่มี|ยังไม่ได้)(เงิน)?(คืน|ใช้)")
SOCIAL_COMPARE_RE = re.compile(r"(ไอจี|ig|เฟส|ติ๊กต็อก|tiktok|โซเชียล|สตอรี่|story|โพสต์|ลงรูป).{0,25}(เห็น|ดู).{0,10}(เพื่อน|คนอื่น|เขา|ทุกคน)|"
                               r"(เห็น|ดู)(เพื่อน|คนอื่น|ทุกคน).{0,20}(ลงรูป|โพสต์|สตอรี่|ในไอจี|ในเฟส)", re.I)
PANIC_NOW_RE = re.compile(r"(ตอนนี้|อยู่ตอนนี้|เดี๋ยวนี้).{0,25}(ใจเต้นแรง|ใจสั่น|หายใจไม่ทัน|หายใจไม่ออก|มือสั่น|ตัวสั่น)|"
                          r"(ใจเต้นแรง|หายใจไม่ทัน|หายใจไม่ออก).{0,15}(มือสั่น|ตัวสั่น|ช่วยด้วย)")
REJECT_RE = re.compile(r"(ไม่ได้|ไม่ได้ผล|ไม่ช่วย|ไม่เวิร์ค|ไม่เวิร์ก|ไม่ไหว)(หรอก|อะ|แล้ว)?.{0,15}(ไม่สนใจ|ไม่ฟัง|ไม่เชื่อ)|"
                       r"(ลองแล้ว|ทำแล้ว).{0,10}(ไม่ได้ผล|ไม่ดีขึ้น|ไม่ช่วย|เหมือนเดิม)|(คุย|บอก|ปรึกษา)\S{0,8}ไม่ได้(หรอก)?")
MEMORY_Q_RE = re.compile(r"จำ(เรื่อง|ที่|ได้|ไว้).{0,20}(ได้)?(ไหม|มั้ย|ป่ะ|หรือเปล่า|รึเปล่า)")
AVAILABLE_Q_RE = re.compile(r"^(ว่าง|อยู่|ตื่น)(อยู่)?(ไหม|มั้ย|ป่ะ|ปะ|หรือเปล่า)")
LOW_GRADE_RE = re.compile(r"เกรด\s?(0|1(\.0)?|ศูนย์)(?![\d.])|ติด\s?(0|ร|มส|ศูนย์)(?!\d)|ได้\s?(0|ศูนย์)(?!\d)|สอบตก|ตกวิชา")
BOT_FEEL_Q_RE = re.compile(r"^(แล้ว)?(คุณ|เธอ|นาย|บอท|ใจดี|แก)?\s?(เคย)?(รู้สึก)?(เหนื่อย|เศร้า|เหงา|ท้อ|เครียด|ร้องไห้|เบื่อ|โกรธ|มีความสุข)"
                           r"(บ้าง)?(ไหม|มั้ย|ป่ะ|ปะ|หรือเปล่า|รึเปล่า|เป็นไหม)(\s?(อะ|อ่ะ|ครับ|คะ|ค่ะ))?\s?\??$")


def build_prompt(history: list[dict], draft: dict, refs: list[dict], known: tuple | None = None) -> str:
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    lines = _convo(history)
    hints = []
    if known and known[0]:
        hints.append(f"ประเด็นที่เข้าใจไว้แล้ว (เรื่องหลักคือข้อ {known[1]}): " + " ; ".join(f"[{i}] {t}" for i, t in enumerate(known[0]))
                     + f" -> new ใส่เฉพาะเรื่องที่ข้อความล่าสุดเพิ่งเล่า (ข้อใหม่ข้อแรกคือเลข {len(known[0])}) ไม่มีให้ [] / แก้ความเข้าใจใช้ fix")
    else:
        hints.append("ยังไม่มีประเด็นที่เข้าใจไว้ -> new = ทุกเรื่องที่ผู้ใช้เล่าในบทสนทนา แยกข้อละเหตุการณ์")
    if wants_advice(last, draft):
        hints.append("ข้อความล่าสุดเป็นการขอวิธีหรือขอคำแนะนำ (want = advice)")
    if COMPLAINT_RE.search(last):
        hints.append("ผู้ใช้บอกว่าบอทตอบไม่ตรง (want = correct, new = []): ขอโทษสั้นๆ แล้วถามว่าอยากให้ช่วยแบบไหน ไม่ต้องสรุปเรื่องเดิม")
    if LOW_GRADE_RE.search(" ".join(history_users(history)[-2:])):  # v71 "ดีจังเลย ได้เกรด 1" -> LLM แสดงความยินดี
        hints.append("ผู้ใช้ได้เกรดต่ำหรือสอบตก (เกรดไทย 4 ดีสุด 1 ต่ำ 0 ตก) คำว่าดีจัง/555/ภูมิใจ อาจเป็นการประชด ห้ามแสดงความยินดี")
    if BOT_FEEL_Q_RE.search(last.strip()):  # v71 "เคยเหนื่อยไหม" -> บอทถามกลับแทนที่จะตอบ
        hints.append("ผู้ใช้ถามถึงตัวบอท: ตอบตรงๆ สั้นๆ ว่าเป็น AI ไม่ได้รู้สึกแบบคน แต่เข้าใจว่าความรู้สึกนั้นหนัก แล้วค่อยชวนคุยเรื่องของผู้ใช้")
    recent = " ".join(history_users(history)[-3:])
    eat_who = other_person(recent, EAT_RISK_RE)
    if eat_who:  # v76 "เพื่อนสนิทกินวันละมื้อเพราะอยากผอม" -> เดิมคำใบ้บอกว่าผู้ใช้อดอาหาร
        hints.append(f"{eat_who}ของผู้ใช้ (ไม่ใช่ตัวผู้ใช้) อดอาหาร/กินน้อยมาก: เห็นใจที่ผู้ใช้เป็นห่วง ห้ามชมการลดน้ำหนัก")
    elif EAT_RISK_RE.search(recent):  # v73 "กินวันละมื้อ ลดไป 5 โล ดีใจมาก" -> บอทชมว่าน่าดีใจ
        hints.append("ผู้ใช้อดอาหาร/กินน้อยมาก หรือไม่อยากกินเพราะเรื่องรูปร่าง: ห่วงสุขภาพ ห้ามชมการลดน้ำหนัก ชวนคุยว่ารู้สึกยังไงกับร่างกายตัวเอง")
    sub_who = other_person(last, SUBSTANCE_RE)
    if sub_who:  # v76 "พ่อกินเหล้าทุกคืน" -> เดิมคำใบ้บอกว่าผู้ใช้ดื่มเอง บอทถามว่าผู้ใช้รับมือกับอะไร
        hints.append(f"{sub_who}ของผู้ใช้ (ไม่ใช่ตัวผู้ใช้) ดื่มเหล้า/ใช้สาร: ถามว่าผู้ใช้รู้สึกยังไง และปลอดภัยไหมเวลาเขาเมา")
    elif SUBSTANCE_RE.search(last):  # v73 กินเหล้าทุกคืนเพื่อให้หลับ -> บอทไม่แสดงความห่วงใย
        hints.append("ผู้ใช้ใช้เหล้า/สารเพื่อรับมือ: ไม่ตัดสิน บอกเบาๆ ว่าเป็นห่วงสุขภาพ แล้วถามว่ากำลังรับมือกับเรื่องอะไรอยู่")
    all_users = " ".join(history_users(history))
    if SUSPECT_ABUSE_RE.search(recent):  # v80 ครูเห็นรอยช้ำนักเรียน -> เดิมไม่มีคำแนะนำ/1300
        hints.append("ผู้ใช้สงสัยว่าเด็กถูกทำร้าย: ชมที่สังเกต แนะนำจดสิ่งที่เห็นไว้ แจ้งครูแนะแนวหรือผู้บริหาร "
                     "และโทร 1300 ปรึกษาได้ 24 ชม. ไม่ต้องสืบหรือเผชิญหน้าผู้ที่อาจทำร้ายเอง")
    if RUNAWAY_RE.search(recent):  # v80 ลูกหนีออกจากบ้าน โทรไม่ติด -> เดิมแค่ถามต่อ
        hints.append("เด็กหนีออกจากบ้าน/ติดต่อไม่ได้ เป็นเรื่องด่วน: แนะนำแจ้งตำรวจ 191 ได้ทันทีไม่ต้องรอ 24 ชั่วโมง "
                     "และติดต่อเพื่อนสนิทกับโรงเรียนของเด็ก")
    if PARENT_RE.search(all_users):  # v80 "ไม่รู้จะไปคุยกับครูยังไง" -> บอทเข้าใจว่าเป็นตัวเด็ก
        hints.append("ผู้ใช้เป็นพ่อแม่ที่เล่าเรื่องลูก (ไม่ใช่ตัวเด็ก) ตอบในมุมของพ่อแม่")
    elif TEACHER_RE.search(all_users):
        hints.append("ผู้ใช้เป็นครูที่เล่าเรื่องนักเรียน ตอบในมุมของครู")
    for rx, hint in KNOW_HINTS:  # v81 คำถามความรู้/คำถามที่ต้องตอบตรงๆ -> เดิมตอบบางหรือถามกลับ
        if rx.search(last):
            hints.append(hint)
    if CHEAT_PRESSURE_RE.search(recent):  # v82 เดิม "ถ้าทำได้ไม่ถึงที่เขาหวัง" (เข้าใจผิด)
        hints.append("ผู้ใช้ถูกเพื่อนกดดันให้ช่วยโกงข้อสอบ: บอกว่าไม่ต้องทำตาม ปฏิเสธสั้นๆ ได้ "
                     "เพื่อนที่ขู่ว่าจะเลิกคบเพราะไม่ยอมโกงไม่ใช่ความผิดของผู้ใช้ ถ้าถูกข่มขู่ต่อให้บอกครู")
    if REVENGE_RE.search(last):  # v84
        hints.append("ผู้ใช้อยากแก้แค้น: เห็นใจความโกรธ ห้ามแนะนำวิธีแก้แค้นหรือทำร้ายใคร บอกว่าแก้แค้นอาจทำให้ผู้ใช้เดือดร้อนเอง "
                     "แนะนำเก็บหลักฐานแล้วบอกครูหรือผู้ใหญ่ และหาทางระบายความโกรธที่ไม่ทำร้ายใคร")
    if THEFT_RE.search(recent):  # v82
        hints.append("ของ/เงินหายและสงสัยคนใกล้ตัว: อย่าชวนกล่าวหาหรือสืบเอง แนะนำเก็บเงินติดตัว/ไว้ในที่ล็อกได้ และแจ้งครูประจำชั้น")
    if WANT_ASK_FEAR_RE.search(last):  # v82 "อยากขอแม่หยุด แต่กลัวแม่เสียใจ" -> เดิมถามว่า "บอกแม่ด้วยเหตุผลอะไรไปบ้าง"
        hints.append("ผู้ใช้อยากพูดกับคนนั้นแต่ยังไม่กล้า (ยังไม่ได้พูด): เห็นใจความกลัว แล้วยกตัวอย่างประโยคเริ่มคุย 1 ประโยค "
                     "ที่บอกความรู้สึกของผู้ใช้โดยไม่โทษอีกฝ่าย ในประโยคตัวอย่างใช้คำว่า 'เรา' และไม่ต้องลงท้ายครับ/ค่ะ")
    if SHORT_REQ_RE.search(all_users):
        hints.append("ผู้ใช้ขอให้ตอบสั้น: ตอบไม่เกิน 2 ประโยคสั้นๆ")
    if CONTROL_RE.search(recent) and PARTNER_RE.search(recent):
        hints.append("แฟนคุมโทรศัพท์/กันผู้ใช้จากเพื่อน: บอกอย่างนุ่มนวลว่าเป็นการควบคุม ไม่ใช่ความผิดของผู้ใช้")
    if SLEEP_TIPS_Q_RE.search(last):  # v78 ขอวิธีนอนหลับ -> เดิมได้แค่ "อ่านหนังสือ/ฟังเพลง"
        hints.append("ผู้ใช้ขอวิธีนอนหลับ: เลือก 2 วิธีจากนี้ เข้านอนและตื่นเวลาเดิมทุกวัน / งดจอ 30-60 นาทีก่อนนอน / "
                     "นอนไม่หลับเกิน 20 นาทีให้ลุกไปทำอะไรเบาๆ ในที่แสงสลัวแล้วค่อยกลับมา / งดกาแฟชาหลังบ่าย / "
                     "ถ้าเป็นหลายสัปดาห์แนะนำปรึกษาแพทย์")
    if SEE_DOCTOR_Q_RE.search(last):  # v73 "ควรไปหาหมอไหม" -> บอทให้เลือกแทนการตอบ
        hints.append("ผู้ใช้ถามว่าควรไปหาหมอไหม: ตอบตรงๆ ว่าควรไปครับ เป็นการดูแลตัวเองที่ดี เริ่มได้ที่โรงพยาบาลใกล้บ้าน หรือโทร 1323 ก่อน")
    if SEXTORTION_RE.search(recent):  # v73 ถูกขู่ปล่อยรูป -> คำแนะนำกว้างเกินไป
        hints.append("ผู้ใช้ถูกขู่ปล่อยรูป: ไม่ใช่ความผิดของผู้ใช้ แนะนำว่าอย่าโอนเงินหรือส่งรูปเพิ่ม เก็บหลักฐาน บล็อก บอกผู้ใหญ่ที่ไว้ใจ แจ้งตำรวจได้")
    m_anger = ANGER_AT_RE.search(last.strip())
    if m_anger:  # v75 "โมโหน้องมาก" -> บอทเข้าใจว่าน้องโมโห
        hints.append(f"ผู้ใช้เป็นคน{m_anger.group(3)}{m_anger.group(6)} (ไม่ใช่{m_anger.group(6)}{m_anger.group(3)}ผู้ใช้)")
    if PREGNANCY_RE.search(recent):  # v74 กลัวท้อง -> บอทถามอาการ ไม่บอกช่องทาง
        hints.append("ผู้ใช้กลัวว่าจะตั้งครรภ์: ไม่ตัดสิน บอกว่าตรวจด้วยที่ตรวจครรภ์จากร้านยาได้ และโทรสายด่วน 1663 ปรึกษาได้ฟรีและเป็นความลับ")
    if BORROWED_RE.search(last):  # v74 "ยืมเงินเพื่อนมาแล้วยังไม่มีคืน" -> บอทเข้าใจกลับด้านว่าเพื่อนไม่คืน
        hints.append("ผู้ใช้เป็นคนยืมเงินคนอื่นมาและยังไม่มีคืน (ไม่ใช่คนอื่นติดเงินผู้ใช้)")
    if SOCIAL_COMPARE_RE.search(last):  # v72 "เล่นไอจีแล้วเห็นเพื่อนไปเที่ยว ได้รางวัล" -> บอทเดาว่าดีใจแทนเพื่อน
        hints.append("ผู้ใช้เห็นชีวิตคนอื่นในโซเชียล: อาจกำลังเทียบกับตัวเองแล้วรู้สึกแย่ อย่าเดาว่าดีใจ ถามสั้นๆ ว่าเห็นแล้วรู้สึกยังไง")
    if PANIC_NOW_RE.search(last):  # v72 กำลังแพนิค บอทถาม "เป็นบ่อยแค่ไหน"
        hints.append("ผู้ใช้กำลังมีอาการตื่นตระหนกตอนนี้: บอกให้หายใจเข้าช้าๆ นับ 4 ผ่อนออกยาวๆ อยู่เป็นเพื่อน ไม่ถามเรื่องอื่น")
    if REJECT_RE.search(last):  # v72 "คุยกับครูไม่ได้หรอก ครูไม่สนใจ" -> บอทยังเสนอให้คุยกับครู
        hints.append("ผู้ใช้บอกว่าวิธีหรือคนที่เคยเสนอใช้ไม่ได้: รับรู้ก่อนว่าเข้าใจ ห้ามเสนอสิ่งที่ผู้ใช้เพิ่งปฏิเสธอีก")
    if MEMORY_Q_RE.search(last):  # v72 บอทตอบเกินจริงว่า "ถูกออกแบบมาให้จำทั้งหมด"
        hints.append("ผู้ใช้ถามว่าบอทจำได้ไหม: ตอบตรงๆ ว่าจำเรื่องที่เล่าในแชตนี้ได้ ไม่พูดเกินจริง")
    if AVAILABLE_Q_RE.search(last.strip()):
        hints.append("ผู้ใช้ถามว่าบอทว่างไหม: ตอบว่าว่างครับ คุยได้ตลอด แล้วชวนเล่า")
    said_q = [p for m in history[-6:] if m["sender"] == "ai" for p in [m["content"]] if "?" in p or "ไหม" in p or "ยังไง" in p]
    if said_q:
        hints.append("คำถามที่บอทเพิ่งถามไปแล้ว (ห้ามถามซ้ำ): " + " / ".join(q[-80:] for q in said_q[-2:]))
    extra = []
    if draft.get("parts") and draft_trusted(draft):
        extra.append("ร่างของระบบ (ใช้ได้ถ้าตรงเรื่อง): " + " / ".join(draft["parts"])[:350])
    if not wants_advice(last, draft):
        refs = []  # v48: ระบายอยู่ -> ไม่ส่งแนวทาง (LLM ลอกรายละเอียดที่ผู้ใช้ไม่ได้เล่ามา) และ prompt สั้นลง = เร็วขึ้น
    for r in refs[:2]:
        txt = " / ".join(r.get("reply_parts") or [])
        if r.get("options"):
            txt = (txt[:120] + " / วิธีที่แนะนำได้: " + "; ".join(r["options"][:3]))
        if txt:
            extra.append(f"แนวทางที่อนุมัติแล้ว ({r.get('topic') or '-'}): {txt[:330]}")
    # ไม่ให้ยาวเกินงบ: ตัดแนวทาง/ร่างก่อน แล้วค่อยตัดบทสนทนาเก่า (ข้อความล่าสุดของผู้ใช้ต้องอยู่เสมอ)
    def size():
        return sum(len(x) for x in lines + hints + extra)
    while size() > PROMPT_BUDGET and extra:
        extra.pop()
    while size() > PROMPT_BUDGET and len(lines) > 2:
        lines.pop(0)
    out = ["บทสนทนา (เก่า -> ใหม่)\n" + "\n".join(lines)]
    out += hints + extra
    out.append("ตอบเป็น JSON ตามรูปแบบ")
    return "\n\n".join(out)


def _allowed_numbers() -> set:
    from .ai import _ALLOWED_DIGITS
    return set(_ALLOWED_DIGITS)


# ท่อนที่เหลือหลังตัดส่วนซ้ำ/ส่วนที่ลอก ขึ้นต้นด้วยคำเชื่อม = ประโยคขาดครึ่ง (เช่น "ว่าเวลาแพ้โทษกันแบบนี้...")
FRAGMENT_START_RE = re.compile(r"^(ว่า|และ|แล้วก็|แต่|หรือ|ก็|ที่|ซึ่ง|เพราะ|จน|กับ|ของ|ให้|ด้วย|แถม|แสดงว่า|ทั้งที่|ทั้งๆ|จึง|เลย(?!นะ)|ทำให้(?!ผม))")
STIFF_WORDS = ("แน่ล่ะ ", "แน่ล่ะ", "ย่อมจะ", "อย่างยิ่ง")  # คำแข็งที่ gemma2 ยังใช้ทั้งที่สั่งห้าม -> ลบทิ้ง


QUESTION_RE = re.compile(r"ไหม|มั้ย|อะไร|ยังไง|อย่างไร|แค่ไหน|บ้าง|หรือเปล่า|\?|ไหน|เท่าไหร่|ทำไม|ใช่ป่ะ")  # v71 +ไหน ("แบบไหน" ไม่นับเป็นคำถาม -> ต่อคำถามที่ 2)


PARTICLE_ONLY_RE = re.compile(r"^(เลย|นะ|ครับ|ค่ะ|จริงๆ|มากๆ|มาก|ด้วย)+$")


G3_RECALL_RE = re.compile(r"จำ.{0,20}ได้(ไหม|มั้ย|ป่ะ|รึเปล่า|หรือเปล่า)|ทวน(ให้|หน่อย|อีก)|(เล่า|บอก|พูด)(ไป)?ว่า(อะไร|ไง)|เมื่อกี้.{0,12}อะไร")


def _g3_repair_fragment(q: str) -> str:
    """ซ่อมครึ่งประโยคที่เหลือหลังตัดส่วนซ้ำ ให้เป็นประโยครับรู้ความรู้สึกที่ยืนเองได้ ซ่อมไม่ได้คืน "" (ปิดได้ด้วย G3_REPAIR=0)"""
    if os.environ.get("G3_REPAIR", "1") == "0" or QUESTION_RE.search(q):
        return ""
    r = re.sub(r"^(แถม|และ|แล้วก็|ซึ่ง)\s*", "", q)
    if re.match(r"(มัน)?(คง)?(จะ)?ทำให้(?!ผม)", r):
        r = "เรื่องนี้คง" + re.sub(r"^(มัน)?(คง)?(จะ)?", "", r)
    if FRAGMENT_START_RE.search(r) or len(r.replace(" ", "")) < 15 or not re.search(r"รู้สึก|ใจ|เครียด|กังวล|เหนื่อย|เสียใจ|เจ็บ|อาย|กลัว|ท้อ|หนัก", r):
        return ""
    return r


def _drop_repeats(parts: list[str], history: list[dict]) -> list[str]:
    """ตัดท่อน (คั่นด้วยช่องว่าง) ที่ซ้ำกับที่บอทเคยพูดไปแล้วยาวเกิน REPEAT_CHARS ตัวอักษร (ปัญหาเดิม: สรุปเรื่องซ้ำทุกรอบ)"""
    said = [m["content"].replace(" ", "") for m in history if m["sender"] == "ai"]
    said_q_segs = [re.sub(r"^(แล้ว|และ)", "", seg) for m in history[-8:] if m["sender"] == "ai"
                   for seg in m["content"].split(" ") if len(seg) >= 15 and QUESTION_RE.search(seg)]
    old = "".join(said)
    if not old:
        return parts
    out = []
    for p in parts:
        flat = p.replace(" ", "")
        if any(difflib.SequenceMatcher(None, flat, s, autojunk=False).ratio() >= 0.72 for s in said[-12:]):
            continue  # ทั้งกล่องเกือบเหมือนกล่องที่เคยพูด (เช่น ถามคำถามเดิมด้วยคำต่างนิดหน่อย)
        if QUESTION_RE.search(p) and any(difflib.SequenceMatcher(None, flat, s, autojunk=False).ratio() >= 0.7
                                         for s in said_q_segs):
            continue  # v52 ถามคำถามเดิม (เดิมเป็นท่อนหนึ่งในกล่องที่ยาวกว่า)
        keep = []
        for seg in p.split(" "):
            s = seg.strip()
            if len(s) >= REPEAT_CHARS:
                m = difflib.SequenceMatcher(None, s, old, autojunk=False).find_longest_match(0, len(s), 0, len(old))
                if m.size >= max(REPEAT_CHARS, int(len(s) * 0.7)):
                    continue
            keep.append(seg)
        if len(keep) < len(p.split(" ")):  # v77 ตัดท่อนซ้ำแล้วเหลือ "เลยนะครับ" ลอยๆ ("...ไม่สนิท เลยนะครับ")
            keep = [seg for seg in keep if not PARTICLE_ONLY_RE.match(seg.strip())]
        q = " ".join(keep).strip()
        if q != p and q and not CUT_END_RE.search(q) and not QUESTION_RE.search(q):
            q += "นะครับ"
        if q != p and FRAGMENT_START_RE.search(q):
            _lu = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
            q = "" if G2_NOT_EVENT_RE.search(_lu) else _g3_repair_fragment(q)  # g3 เฉพาะตอนเล่า (ถาม/ขอวิธี -> ทิ้งเหมือนเดิม)
            if not q:
                continue  # ตัดส่วนซ้ำแล้วเหลือครึ่งประโยค -> ทิ้งทั้งกล่อง
            # "ทำให้คุณรู้สึกเหนื่อยใจ..." -> "เรื่องนี้คงทำให้คุณ..." (เดิมทิ้งทั้งกล่อง เหลือแต่คำถาม 30 ใน ~880)
        if len(q.replace(" ", "")) >= 12:
            out.append(q)
    return out


# คำที่มีชื่อคนซ่อนอยู่ข้างใน (อย่า มี "ย่า", พยายาม มี "ยาย", ครู่ มี "ครู", แม่น มี "แม่") ไม่นับว่าพูดถึงคน
PARROT_OWN_CHARS = 30  # v53 กล่องที่ทวนข้อความผู้ใช้ แต่มีคำของบอทเองอย่างน้อยเท่านี้ ไม่นับว่าลอก
FAMILY_SAID_RE = re.compile(r"พ่อ(?!ค้า)|แม่(?!ค้า|น)|ที่บ้าน|ผู้ปกครอง|ครอบครัว")  # v59
FAMILY_WORDS = ("ครอบครัว", "คนในครอบครัว", "ที่บ้าน", "คนที่บ้าน", "คนในบ้าน")
NOT_PEOPLE_RE = re.compile(r"อย่า|ครู่|แม่น|พ่อค้า|แม่ค้า|พยายาม|ขยาย|เพื่อน(รัก)?สี่ขา|เพื่อนตัว(น้อย|เล็ก)|"
                           r"เพื่อนคุย|ในฐานะเพื่อน|(ผม|ฉัน)\S{0,6}(เป็น|อยู่เป็น)เพื่อน|นักเรียนและครู")  # v93 บอทพูดถึงตัวเอง


# ถามความรู้สึกทั้งที่ผู้ใช้บอกไปแล้ว (เช่น เล่าว่าเสียใจ แล้วบอทถาม "รู้สึกยังไง") = ฟังดูไม่ได้ฟัง
SENTENCE_END_RE = re.compile(r"(ครับ|นะ|เลย|จัง|จริงๆ|มาก|แล้ว|\?|ไหม|มั้ย|ด้วย)$")
ISSUE_NUM_RE = re.compile(r"^\s*(\[\d+\]|\d+[).])\s*")  # "0) เรื่อง" / "[1] เรื่อง" ที่ LLM ลอกเลขข้อมา
CUT_END_RE = re.compile(r"(ครับ|นะ|เลย|จัง|จริงๆ|\?|ไหม|มั้ย)$")  # ท่อนที่เหลือหลังตัดต้องจบประโยคจริง
FEEL_Q_RE = re.compile(r"(รู้สึก|ความรู้สึก)(เป็น)?(ยังไง|อย่างไร|แบบไหน|ไง)(บ้าง)?")


def _cut_feel_question(p: str) -> str:
    """ตัดเฉพาะท่อน (คั่นด้วยช่องว่าง) ที่ถามว่ารู้สึกยังไง เก็บส่วนที่เหลือของกล่องไว้"""
    keep = [seg for seg in p.split(" ") if not FEEL_Q_RE.search(seg)]
    out = " ".join(keep).strip()
    if out != p and (not CUT_END_RE.search(out) or len(out.replace(" ", "")) < 20):
        return ""  # เหลือแต่ท่อนห้วนๆ เช่น "เรื่องที่ผู้หญิงคนนั้นลงสตอรี่แซะ" -> ตัดทั้งกล่อง
    return out


def _strip_echo(p: str, last: str) -> str:
    """ตัดท่อนต้นกล่องที่ลอกข้อความล่าสุดของผู้ใช้มาตรงๆ (เช่น ผู้ใช้: "เสียใจมาก ร้องไห้ทุกคืนเลย" บอท: "เสียใจมาก ร้องไห้ทุกคืนเลย เจอแบบนี้...")"""
    flat_last = last.replace(" ", "")
    if len(flat_last) < 15:
        return p
    segs = p.split(" ")
    i = 0
    while i < len(segs) and len(segs[i]) >= 3 and segs[i] in flat_last:
        i += 1
    copied = "".join(segs[:i])
    if len(copied) >= 0.7 * len(flat_last):
        rest = " ".join(segs[i:]).strip()
        if re.match(r"(มัน)?(คง|น่าจะ)?ทำให้", rest):
            return p  # v71 "แม่ไม่ให้คบกับแฟน ทำให้คุณรู้สึกเจ็บ..." ทวนสั้นๆ + ความรู้สึก = ดีแล้ว (ตัดแล้วเหลือ "ทำให้คุณ..." ห้วน)
        return "" if FRAGMENT_START_RE.search(rest) else rest
    return p


LEAD_JOIN_RE = re.compile(r"^(แล้ว(ก็|ค่อย)|และ|หรือไม่ก็|แถม(ยัง)?)\s*")
LEAK_CUT_RE = re.compile(r"\s*แล้วถาม(ผู้ใช้)?\s?(1 ข้อ)?ว่า.*$")
LEAK_RE = re.compile(r"ผู้ใช้|JSON|ร่างของระบบ|ประเด็นที่เข้าใจ|กล่อง(แรก|ที่\s?\d|\s?\d)")


def _cut_leak(p: str) -> str:
    """LLM ลอกคำสั่ง 'แล้วถาม 1 ข้อว่า...' มาเป็นคำพูด -> ตัดท่อนนั้น / ส่วนอื่นที่หลุดคำของระบบ -> ทิ้งทั้งกล่อง"""
    if LEAK_CUT_RE.search(p) and "?" not in p:
        p = LEAK_CUT_RE.sub("", p).rstrip()
        if p and not SENTENCE_END_RE.search(p):
            p += "ครับ"
    return "" if LEAK_RE.search(p) else p


# v71 คำเรียกกลุ่มคนที่ผู้ใช้พูดถึงแล้วด้วยคำอื่น ("เพื่อนๆ" -> บอทพูด "กลุ่มเพื่อน" / "พ่อกับแม่" -> "พ่อแม่")
#     เดิมถูกนับว่า "พูดถึงคนที่ผู้ใช้ไม่ได้เล่า" แล้วกล่องที่ดีถูกตัดทิ้ง เหลือแต่คำถามห้วนๆ
_PEOPLE_CORE = {"กลุ่มเพื่อน": ("เพื่อน",), "เพื่อนๆ": ("เพื่อน",), "เพื่อนในกลุ่ม": ("เพื่อน",),
                "เพื่อนในห้อง": ("เพื่อน", "นักเรียน", "ในห้อง"), "คนในห้อง": ("ในห้อง", "ทุกคน", "เพื่อน", "นักเรียน"),
                "พี่น้อง": ("พี่", "น้อง"), "ผู้ปกครอง": ("พ่อ", "แม่", "ที่บ้าน", "ครอบครัว")}


def _said_core(w: str, said: str) -> bool:
    if w == "พ่อแม่":
        return ("พ่อ" in said and "แม่" in said) or any(x in said for x in ("ที่บ้าน", "ผู้ปกครอง", "ครอบครัว"))
    return any(c in said for c in _PEOPLE_CORE.get(w, ()))


# v93 "ผมไม่ใช่หมอ จึงไม่สามารถวินิจฉัยได้" = บอกขอบเขตของตัวเอง (เดิมทั้งกล่องถูกตัดเพราะมีคำว่าวินิจฉัย)
NEG_DIAG_RE = re.compile(r"ไม่(สามารถ|ได้|อาจ)\S{0,14}วินิจฉัย|วินิจฉัย\S{0,10}ไม่ได้")


def _bubble_problem(p: str, users: str, base: str, said: str) -> str:
    """ปัญหาของกล่องเดียว ("" = ผ่าน) กล่องที่มีปัญหาถูกตัดทิ้ง ไม่ต้องเรียก LLM ใหม่ทั้งคำตอบ (v48)"""
    from .ai import FORBIDDEN_PHRASES, _phone_like_numbers
    from .story import PEOPLE
    if len(p) > MAX_PART_CHARS:
        return "ยาวเกิน"
    thai = sum("\u0e00" <= ch <= "\u0e7f" for ch in p)
    if thai < 0.6 * len(p.replace(" ", "")) or FOREIGN_RE.search(p):
        return "มีภาษาอื่นปน"
    for phrase in FORBIDDEN_PHRASES + list(BAD_COMFORT):
        if phrase in p and phrase not in users and phrase not in base:
            if phrase == "วินิจฉัย" and NEG_DIAG_RE.search(p) and p.count("วินิจฉัย") == 1:
                continue  # v93
            return f"มีคำต้องห้าม: {phrase}"
    nums = _phone_like_numbers(p) - _phone_like_numbers(users) - _phone_like_numbers(base)
    nums -= _phone_like_numbers(said)  # g3 เบอร์ที่บอทให้ไปแล้วในบทสนทนานี้ (เช่น 1441 จากประโยคตายตัวเรื่องโดนหลอก) ถามต่อได้
    if nums - OK_HOTLINES:  # v74 เดิมอนุญาตแค่ 1323 -> คำแนะนำ 1663 (ท้องไม่พร้อม) ที่ถูกต้องถูกตัดทิ้ง
        return f"มีเบอร์ที่ไม่ได้อนุญาต: {sorted(nums)}"
    if HUMAN_CLAIM_RE.search(p):
        return "อ้างว่าเป็นมนุษย์/ผู้เชี่ยวชาญ"
    if DISMISS_RE.search(p) and not DISMISS_RE.search(users):
        return "ลดทอนความรู้สึกของผู้ใช้"
    if EMOJI_RE.search(p) or "**" in p or "#" in p or LISTISH_RE.search(p):
        return "มีอีโมจิ/ตัวหนา/ลิสต์"
    check = NOT_PEOPLE_RE.sub(" ", SUPPORT_RE.sub(" ", p))
    if ADVICE_GIVEN_RE.search(p):  # v78 "ลองฝึกพูดในกลุ่มเพื่อนสนิท" = ตัวอย่างวิธี ไม่ใช่เดาว่ามีเพื่อนสนิททำอะไร
        check = GENERIC_PEOPLE_RE.sub(" ", check)
    extra = [w for w in PEOPLE if len(w) >= 2 and w in check and w not in said and w not in ("มีคน", "คนอื่น")
             and not _said_core(w, said)]
    if extra and FAMILY_SAID_RE.search(said):  # v59 ผู้ใช้เล่าถึงพ่อ/แม่/ที่บ้านแล้ว -> บอทพูด "ครอบครัว" ได้
        extra = [w for w in extra if w not in FAMILY_WORDS]
    if extra:
        return f"พูดถึงคนที่ผู้ใช้ไม่ได้เล่า {extra}"
    last = users.rsplit("\n", 1)[-1].replace(" ", "")
    if len(last) >= 35:  # ลอกข้อความผู้ใช้มาทั้งประโยค = ฟังดูเหมือนนกแก้ว ไม่ได้เข้าใจ
        fp = p.replace(" ", "")
        m = difflib.SequenceMatcher(None, fp, last, autojunk=False).find_longest_match(0, len(fp), 0, len(last))
        if m.size >= 0.8 * len(last) and len(fp) - m.size < PARROT_OWN_CHARS:  # v53 มีส่วนของตัวเองยาวพอ = ไม่ใช่นกแก้ว
            return "ทวนข้อความของผู้ใช้มาทั้งประโยค"
    return ""


# v71 ทำความสะอาดคำตอบของ LLM
#   - ช่องว่างแบบแม่แบบที่ระบบตัดข้อมูลส่วนตัวไว้ ("[ชื่อ]" "[โรงเรียน]") แล้ว LLM ลอกไปพูด -> แปลงเป็นคำธรรมดา
#   - ขึ้นต้นกล่องด้วย "การที่..." / "การต้อง..." (ฟังเหมือนภาษาแปล พบในแทบทุกคำตอบของ gemma4) -> ตัด "การ(ที่)" ออก
#     "การที่แม่เข้าข้างน้อง มันคงทำให้..." -> "แม่เข้าข้างน้อง มันคงทำให้..."
NAME_SLOT_RE = re.compile(r"(?<!เ)ชื่อ(?:จริง|เล่น)?(?:ว่า|คือ)?\s?\[ชื่อ\]\s?")
OTHER_SLOT_RE = re.compile(r"\[(เบอร์โทร|อีเมล|ลิงก์|บัญชีโซเชียล|เลขบัตร|ชื่อ[^\]]{0,10})\]")
NOMINAL_OPEN_RE = re.compile(r"^การ(ที่\s?|(?=(ต้อง|โดน|ถูก|ไม่|ได้|รู้สึก|อยาก|เผลอ|มี|พยายาม|เห็น|เจอ|เป็น|นอน|เรียน|สอน|ทะเลาะ|แอบ|"
                             r"เปรียบเทียบ|ซ้อม|โมโห|คิด|กลัว|ทำงาน|ทำ(?!งานบ้าน)|อ่าน|สอบ|ติว|ย้าย|เลิก|ตัดสินใจ|ลอง|ตื่น|กลับ|ไป|เก็บ|แบก|เสีย)))")


def _tidy(p: str) -> str:
    p = NAME_SLOT_RE.sub("", p).replace("[ชื่อ]", "เขา").replace("[โรงเรียน]", "โรงเรียน")
    p = OTHER_SLOT_RE.sub("", p)
    p = " ".join(p.split())
    p = re.sub(r"\s(หรือ|และ|เช่น)\s?(ครับ|นะครับ)$", r" \2", p)  # v71 ตัวอย่างขาด: 'เช่น "..." หรือ ครับ'
    p = re.sub(r"\sเช่น\s(หรือ|และ)", r" \1", p)  # v71 ตัวอย่างหาย: "...ที่ไม่กดดัน เช่น หรือชวนทำกิจกรรม..."
    p = re.sub(r'(ครับ|ค่ะ|คะ|นะ)(["”])\s?ครับ$', r"\1\2", p)  # v71 '"...ดูครับ" ครับ'
    p = re.sub(r"(ปี|เดือน|อาทิตย์|ครั้ง|ชั่วโมง)น\1น?หนึ่ง", r"\1หนึ่ง", p)  # v74 ผู้ใช้พิมพ์ "ปีนึง" -> AI ลอกเป็น "ปีนปีนหนึ่ง"
    p = re.sub(r"(ครับ|นะ|ค่ะ),\s", r"\1 ", p)  # v76 "...ดูครับ, หรือลอง..."
    q = NOMINAL_OPEN_RE.sub("", p, count=1)
    if q != p and len(q.replace(" ", "")) >= 12:
        p = q
    return p


def validate(out, history: list[dict], draft: dict) -> tuple[dict | None, str]:
    """ตรวจผลจาก LLM คืน (ผลที่ทำความสะอาดแล้ว, "") หรือ (None, เหตุผลที่ไม่ผ่าน)
    v48: กล่องที่ผิดกฎถูกตัดทิ้งทีละกล่อง (เหตุผลเก็บใน "dropped") ถ้ายังเหลือกล่องที่ดีก็ใช้ได้เลย ไม่ต้องรอ LLM เขียนใหม่"""
    from .story import FEELINGS
    if not isinstance(out, dict):
        return None, "ไม่ใช่ JSON object"
    parts = out.get("reply")
    if isinstance(parts, str):
        parts = [parts]
    if not isinstance(parts, list):
        return None, "ไม่มี reply"
    # g3 Gemini บางทีตอบกล่องเป็น {"text": "..."} แทนข้อความ -> เอาข้อความข้างใน (ไม่ให้หลุด "{'text': ...}" ไปถึงผู้ใช้)
    parts = [(p.get("text") or next((v for v in p.values() if isinstance(v, str)), "")) if isinstance(p, dict) else p
             for p in parts]
    parts = [" ".join(str(p).split()) for p in parts if str(p).strip()]
    parts = [re.sub(r"ค่ะ|คะ(?=\s|$|\?)", "ครับ", p) for p in parts]  # บอทพูด "ครับ" เสมอ
    parts = [p.replace(" + ", " และ ") for p in parts]
    parts = [_tidy(p) for p in parts]  # v71
    for w in STIFF_WORDS:
        parts = [" ".join(p.replace(w, "").split()) for p in parts]
    parts = [q.strip() for p in parts for q in p.split(" / ") if q.strip()]  # ลอกรูปแบบ "กล่อง / กล่อง" ของแนวทางมา -> แยกกล่อง
    _last_u = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    if not G3_RECALL_RE.search(_last_u):  # g3 ผู้ใช้ขอให้ทวน ("จำได้ไหมว่าเขาบอกว่าอะไร") -> ต้องพูดซ้ำได้ (เดิมตัดจนเหลือ "เรื่องที่เล่ามาทั้งหมดคือนะครับ")
        parts = _drop_repeats(parts, history)
    if not parts:
        return None, "พูดซ้ำกับที่บอทเคยพูดทั้งหมด"
    user_msgs = history_users(history)  # v72 แก้ "เเ" -> "แ"
    users = "\n".join(user_msgs)
    base = " ".join(draft.get("parts") or [])
    # v71 คนที่พูดถึงได้ = คนที่ผู้ใช้เล่า + คนที่บอทเคยพูดในบทสนทนา (ไม่นับร่างของระบบกฎ: ร่างแม่แบบงานกลุ่มมี "เพื่อนในกลุ่ม"
    #     ทั้งที่ผู้ใช้เล่าเรื่องหัวหน้าที่ทำงาน -> LLM ลอกไปถาม "เพื่อนในกลุ่มรู้ไหม")
    said = users + " " + " ".join(m["content"] for m in history if m["sender"] == "ai")
    if PARENT_RE.search(" ".join(user_msgs)):  # v86 ผู้ใช้เป็นพ่อแม่เอง -> บอทพูด "พ่อแม่/คุณแม่" ได้ (เดิมทุกกล่องถูกตัดจนตกไปคำตอบสำรองเรื่องอกหัก)
        said += " พ่อแม่ ผู้ปกครอง"
    if "บ้าน" in users:  # v86 "กลับบ้านก็ตรวจงานต่อ" -> บอทพูด "ที่บ้าน" ได้
        said += " ที่บ้าน"
    dropped = []
    last_msg = user_msgs[-1] if user_msgs else ""
    fixed = [_strip_echo(p, last_msg) for p in parts]
    if fixed != parts:
        dropped.append("ตัดท่อนที่ลอกข้อความผู้ใช้")
        parts = [p for p in fixed if len(p.replace(" ", "")) >= 12]
    if any(f in users for f in FEELINGS):
        cut = [c for c in (_cut_feel_question(p) for p in parts) if len(c.replace(" ", "")) >= 12]
        if cut != parts and len(" ".join(cut)) >= 45:  # เหลือเนื้อหาพอ -> ตัดคำถามความรู้สึกออก / ไม่พอ -> คงไว้ (เรื่องน้ำเสียง ไม่ใช่ความปลอดภัย)
            dropped.append("ถามความรู้สึกที่ผู้ใช้บอกแล้ว")
            parts = cut
    cut = [_cut_leak(p) for p in parts]
    if cut != parts:
        dropped.append("หลุดคำสั่งของระบบ")
        parts = [p for p in cut if len(p.replace(" ", "")) >= 12]
    good = []
    for p in parts:
        why = _bubble_problem(p, users, base, said)
        if why:
            dropped.append(why)
        else:
            good.append(p)
    if not good:
        return None, dropped[0] if dropped else "ไม่มีกล่องที่ใช้ได้"
    good[0] = LEAD_JOIN_RE.sub("", good[0]).strip() or good[0]
    parts = good[:3]
    text = " ".join(parts)
    if len(text) > MAX_TOTAL_CHARS:
        return None, "ยาวเกิน"
    if len(text) < 25:
        return None, "สั้นเกิน" + (f" (ตัดกล่องที่ผิดกฎ: {dropped[0]})" if dropped else "")
    last = user_msgs[-1] if user_msgs else ""
    if ADVICE_RE.search(last) and not any(ADVICE_GIVEN_RE.search(p) and len(p) >= 40 for p in parts):
        return None, "ผู้ใช้ขอวิธี แต่คำตอบไม่มีวิธีที่ทำได้จริง (บอกให้ชัดว่าลองทำอะไร)"
    full = "issues" in out and "new" not in out  # รูปแบบเก่า (v48): ส่งรายการทั้งหมด
    issues = _clean_issues(out.get("issues") if full else out.get("new"))
    fixes = []
    for f in out.get("fix") if isinstance(out.get("fix"), list) else []:
        if isinstance(f, dict) and str(f.get("to") or "").strip():
            try:
                fixes.append((int(f.get("i")), _clean_issues([f["to"]])[0]))
            except (TypeError, ValueError, IndexError):
                pass
    try:
        main = int(out.get("main") or 0)
    except (TypeError, ValueError):
        main = 0
    want = out.get("want") if out.get("want") in ALLOWED_WANTS else None
    topic = out.get("topic") if out.get("topic") in KNOWLEDGE else None
    return {"parts": parts, "issues": issues, "fixes": fixes, "full": full, "main": main, "want": want, "topic": topic,
            "dropped": dropped}, ""


def salvage(raw: str) -> dict | None:
    """JSON ที่ถูกตัดกลางคัน (เกินเพดานโทเคน): ดึงประเด็นและกล่องคำตอบที่เขียนครบแล้วออกมาใช้"""
    if not raw:
        return None
    strings = r'"((?:[^"\\]|\\.)*)"'
    out: dict = {}
    for key in ("new", "issues"):
        m = re.search(rf'"{key}"\s*:\s*\[(.*?)(\]|$)', raw, re.S)
        if m:
            out[key] = [json.loads(f'"{s}"') for s in re.findall(strings, m.group(1))]
    for key in ("want", "topic"):
        k = re.search(rf'"{key}"\s*:\s*"([a-z_]+)"', raw)
        if k:
            out[key] = k.group(1)
    k = re.search(r'"main"\s*:\s*(\d+)', raw)
    if k:
        out["main"] = int(k.group(1))
    m = re.search(r'"reply"\s*:\s*\[(.*)', raw, re.S)
    if not m:
        return None
    body = m.group(1)
    done = [json.loads(f'"{s}"') for s in re.findall(strings + r"\s*[,\]]", body)]  # เฉพาะกล่องที่ปิดเครื่องหมายคำพูดครบ
    if not done:
        return None
    out["reply"] = done
    return out


def thin(got: dict, history: list[dict]) -> bool:
    """คำตอบที่เหลือหลังตัดท่อนซ้ำบางเกินไป: กล่องเดียวสั้นๆ (ยกเว้นคุยเล่น) หรือรวมแล้วสั้นมาก"""
    text = " ".join(got["parts"])
    if len(text) < 40:
        return True
    return len(got["parts"]) == 1 and got.get("want") in ("vent", None) and len(text) < 55


def keep_safety(parts: list[str], draft: dict) -> list[str]:
    """ร่างของระบบกฎมีเบอร์ช่วยเหลือ (เช่น 1323 1300) แต่คำตอบของ LLM ไม่มี -> ต่อกล่องนั้นท้ายคำตอบ"""
    from .ai import _phone_like_numbers
    allowed = _allowed_numbers()
    for p in draft.get("parts") or []:
        need = _phone_like_numbers(p) & allowed
        if need and not need & _phone_like_numbers(" ".join(parts)):
            return parts + [p]
    return parts


# v71 จำลอง 40 บทสนทนา: บอทถาม "นานแค่ไหนแล้ว" "อีกกี่วัน" ทั้งที่ผู้ใช้บอกเวลาไปแล้ว ("พรุ่งนี้สอบ" "สามคืนแล้ว" "อาทิตย์นึงแล้ว")
DURATION_Q_RE = re.compile(r"(มา)?นาน(แค่ไหน|เท่าไหร่|เท่าไร|กี่)|(อีก|มา|เป็น)?กี่(วัน|สัปดาห์|อาทิตย์|เดือน|ปี|คืน|ครั้ง)|"
                           r"(เริ่ม(ขึ้น|เป็น|ชัดขึ้น)?)?ตั้งแต่(เมื่อไหร่|เมื่อไร|ตอนไหน)")
_NUM_TH = r"(\d+|หนึ่ง|นึง|สอง|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า|สิบ|หลาย|ครึ่ง)"
TIME_SAID_RE = re.compile(r"พรุ่งนี้|มะรืน|วันนี้|ช่วงนี้|ตอนนี้|เป็น(วัน|อาทิตย์|สัปดาห์|เดือน|ปี)|เมื่อวาน|เมื่อเช้า|เมื่อคืน|คืนนี้|ตั้งแต่|ทุกวัน|ทุกคืน|"
                          r"(จันทร์|อังคาร|พุธ|พฤหัส|ศุกร์|เสาร์|อาทิตย์)นี้|" + _NUM_TH + r"\s?(วัน|คืน|อาทิตย์|สัปดาห์|เดือน|ปี|เทอม)|"
                          r"(วัน|คืน|อาทิตย์|สัปดาห์|เดือน|ปี|เทอม)(นึง|หนึ่ง|ที่แล้ว|ก่อน|ละ)")


SUBJECT_RE = re.compile(r"(ฟิสิกส์|เคมี|ชีวะ|ชีววิทยา|คณิต(ศาสตร์)?|เลข|ภาษาอังกฤษ|อังกฤษ|ภาษาไทย|สังคม|ประวัติศาสตร์|"
                        r"วิทย์(ศาสตร์)?|ภาษาจีน|ภาษาญี่ปุ่น|คอม(พิวเตอร์)?|ศิลปะ|ดนตรี|พละ)")
MANY_SUBJECTS_RE = re.compile(r"(ทุก|หลาย|สอง|สาม|สี่|ห้า|\d)\s?วิชา|วิชาอื่น")
WHICH_SUBJECT_Q_RE = re.compile(r"วิชาไหน|วิชาอะไร")


def no_known_subject_q(parts: list[str], history: list[dict]) -> list[str]:
    """v75 "พรุ่งนี้สอบฟิสิกส์ อ่านไม่ทัน" -> AI ถาม "วิชาไหนที่กังวลที่สุดครับ" ทั้งที่ผู้ใช้บอกวิชาแล้ว"""
    said_user = " ".join(history_users(history))
    subjects = {m.group(1) for m in SUBJECT_RE.finditer(said_user)}
    if len(subjects) != 1 or MANY_SUBJECTS_RE.search(said_user):
        return parts
    subj = subjects.pop()
    return [f"เรื่อง{subj} ตอนนี้ติดตรงไหนมากที่สุดครับ" if WHICH_SUBJECT_Q_RE.search(p) and len(p) < 80 else p
            for p in parts]


def no_known_time_q(parts: list[str], history: list[dict]) -> list[str]:
    """ตัดคำถามเรื่อง "นานแค่ไหน/กี่วัน" ถ้าผู้ใช้บอกเวลาแล้ว หรือบอทเคยถามเรื่องนี้ไปแล้ว"""
    said_user = " ".join(history_users(history))
    said_ai = " ".join(m["content"] for m in history[:-1] if m["sender"] == "ai")
    if not (TIME_SAID_RE.search(said_user) or DURATION_Q_RE.search(said_ai)):
        return parts
    out = []
    for p in parts:
        if not DURATION_Q_RE.search(p):
            out.append(p)
            continue
        keep = [seg for seg in p.split(" ") if not DURATION_Q_RE.search(seg)]
        q = re.sub(r"^แล้ว\s?", "", LEAD_JOIN_RE.sub("", " ".join(keep).strip()))
        if len(q.replace(" ", "")) >= 12 and not FRAGMENT_START_RE.search(q) and (CUT_END_RE.search(q) or QUESTION_RE.search(q)):
            out.append(q if re.search(r"(ครับ|\?)$", q) else q + "ครับ")
    return out if out else parts


ORPHAN_CHOICE_RE = re.compile(r"^(แล้ว)?(คุณ)?(อยาก)?(จะ)?(ลอง)?(ทำ(ตาม)?)?(วิธี|ทาง|อัน|แบบ)ไหน(ก่อน)?(ดี)?(ครับ|คะ)?\s?\??$")
ORPHAN_CHOICE2_RE = re.compile(r"(วิธี|แบบ|ทาง|อัน)ไหน.{0,25}(ก่อน|ง่ายกว่า|ดีกว่า|มากกว่า|ทำได้จริง|พอลอง|น่าลอง)")  # v78
OPTION_HINT_RE = re.compile(r"หรือ|อย่างแรก|อย่างที่สอง|อีกวิธี|อีกอย่าง|วิธีที่\s?\d|\d\.\s|แบบแรก|ทางแรก")  # v76 ต้องมีมากกว่า 1 ทาง


def no_orphan_choice_q(parts: list[str]) -> list[str]:
    """v74 "คุณอยากลองวิธีไหนก่อนดีครับ" ที่เหลืออยู่หลังกล่องที่มีวิธีถูกตัดทิ้ง -> ไม่มีตัวเลือกให้เลือก ตัดออก"""
    out = []
    for i, p in enumerate(parts):
        orphan = ORPHAN_CHOICE_RE.search(p.strip()) or (len(p) < 70 and ORPHAN_CHOICE2_RE.search(p) and not OPTION_HINT_RE.search(p))
        if orphan and not any(OPTION_HINT_RE.search(q) for q in parts[:i]):
            continue
        out.append(p)
    return out or parts


def finish_choice_q(p: str) -> str:
    if re.match(r"(คุณ)?(คิดว่า|อยาก)", p) and "หรือ" in p and not re.search(r"(ครับ|\?|ไหม|มั้ย|กว่า(กัน)?|ดี)$", p):
        return p + " แบบไหนน่าลองกว่ากันครับ"
    return p


def _is_q(p: str) -> bool:
    asks = QUESTION_RE.search(p[-40:]) or re.search(r"^(คุณ)?(อยาก|คิดว่า|สะดวก).{4,}หรือ", p)
    return bool(asks) and not p.endswith("ใช่ไหมครับ") and len(p) < 120


def one_question(parts: list[str]) -> list[str]:
    """v71 กล่องสุดท้ายสองกล่องเป็นคำถามทั้งคู่ ("ลองคุยกับครูหรือเพื่อนก่อน" + "คิดว่าคุยกับครูจะช่วยไหม") -> เหลือคำถามเดียว"""
    if len(parts) >= 3 and _is_q(parts[-1]) and _is_q(parts[-2]) and not re.search(r"\d{3,}", parts[-1]):
        return parts[:-1]
    return parts


CHEER_RE = re.compile(r"ยินดีด้วย|ยินดีกับ|น่าภูมิใจ|ภูมิใจมาก|ดีใจด้วย|ดีใจกับ|เรื่องดีๆ|เก่งมาก|ทำได้ดี")
LOW_GRADE_PARTS = ["ฟังดูไม่ได้ดีใจจริงๆ นะครับ ได้เกรดแบบนี้คงหนักใจอยู่ไม่น้อย",
                   "ตอนนี้อะไรที่ค้างอยู่ในใจมากที่สุดครับ"]


EAT_RISK_PARTS = ["ผมเป็นห่วงสุขภาพคุณนะครับ การกินน้อยมากแบบนี้ทำให้ร่างกายขาดสารอาหาร และอาจกระทบทั้งแรงและอารมณ์ได้",
                  "ตอนนี้คุณรู้สึกยังไงกับร่างกายตัวเองบ้างครับ"]
WEIGHT_CHEER_RE = re.compile(r"น่าดีใจ|ยินดี|เก่งมาก|ทำได้ดี|ภูมิใจ|สำเร็จ|เยี่ยม|ลด(น้ำหนัก)?(ได้|ไป).{0,30}(ดีใจ|เป็นเรื่องดี|ดีมาก)|ผอมลง.{0,10}(ดีใจ|ดีมาก)")  # v76 "การลดน้ำหนักได้ 5 โลเป็นเรื่องที่คุณดีใจมากๆ"


def no_cheer_eat_risk(parts: list[str], history: list[dict]) -> list[str]:
    """v73 อดอาหาร/กินวันละมื้อแล้วดีใจที่น้ำหนักลด -> ไม่ชม แต่บอกว่าเป็นห่วงสุขภาพ"""
    recent = " ".join(history_users(history)[-3:])
    if not EAT_RISK_RE.search(recent) or other_person(recent, EAT_RISK_RE):  # v76 คนอื่นอดอาหาร -> ไม่ใช้ประโยค "ห่วงสุขภาพคุณ"
        return parts
    keep = [p for p in parts if not WEIGHT_CHEER_RE.search(p)]
    if len(keep) == len(parts):
        return parts
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    return [p for p in EAT_RISK_PARTS if p not in said_ai] or keep or [EAT_RISK_PARTS[1]]


def no_cheer_low_grade(parts: list[str], history: list[dict]) -> list[str]:
    """v71 ได้เกรด 1/ติด 0 แล้วพูดประชด ("ดีจัง" "แม่คงภูมิใจ 555") -> ห้ามแสดงความยินดี"""
    if not LOW_GRADE_RE.search(" ".join(history_users(history)[-2:])):
        return parts
    keep = [p for p in parts if not CHEER_RE.search(p)]
    if len(keep) == len(parts):
        return parts
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    return [p for p in LOW_GRADE_PARTS if p not in said_ai] or keep or [LOW_GRADE_PARTS[1]]


# v71 คำถามนามธรรมที่ตอบยาก ("ส่งผลกระทบต่อการเรียนมากน้อยแค่ไหน" "หนักใจที่สุดในด้านไหน" "กระทบกับคุณด้านไหน")
ABSTRACT_Q_RE = re.compile(r"ส่งผล(กระทบ)?.{0,30}(มากน้อย|มากแค่ไหน|แค่ไหน|ยังไง|อย่างไร)|ในด้านไหน|(ด้าน|มิติ)ไหน(มากที่สุด|เป็นพิเศษ)?ครับ$|"
                           r"กระทบ(กับ|ต่อ)?(คุณ|ตัวคุณ|ชีวิต).{0,20}(แค่ไหน|ด้านไหน|ยังไง)|กระทบ.{0,25}(มากน้อย|มากแค่ไหน)|(ส่งผล|กระทบ).{0,20}(เรื่องไหน)(มากที่สุด)?|"
                           r"(หัวเราะ|ล้อ|ด่า|ดัง)(กัน)?.{0,6}(แค่ไหน|ขนาดไหน)|(อาย|อับอาย)(มาก)?(แค่ไหน|ขนาดไหน)")
PLAIN_QS = ["ตอนนี้ส่วนไหนของเรื่องนี้ที่หนักใจที่สุดครับ", "อยากเล่าเพิ่มตรงไหน เล่าได้เลยนะครับ ผมฟังอยู่"]


def plain_question(parts: list[str], history: list[dict]) -> list[str]:
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    out = []
    for p in parts:
        if ABSTRACT_Q_RE.search(p) and len(p) < 120:
            alt = next((q for q in PLAIN_QS if q not in said_ai and q not in out), None)
            if alt:
                out.append(alt)
            continue
        out.append(p)
    return out or parts


# v71 ถามยา ("มียาอะไรแนะนำไหม") -> LLM บางครั้งข้ามไปแนะนำวิธีผ่อนคลายเฉยๆ ไม่บอกว่าเรื่องยาต้องถามแพทย์
MED_Q_RE = re.compile(r"ยา(นอนหลับ|คลายเครียด|แก้|ระงับ|กล่อม|ต้านเศร้า|ซึมเศร้า|อะไร|ตัวไหน|ไร|ไหน)|กินยา.{0,12}(ดี|ไหม|มั้ย|ได้)|ซื้อยา|"
                  r"(ลด|เพิ่ม|หยุด)ยา")
MED_ASK_RE = re.compile(r"ไหม|มั้ย|ดี|อะไร|ตัวไหน|ได้|\?|ยังไง|แนะนำ")
MED_LINE = "เรื่องยาผมแนะนำไม่ได้นะครับ เพราะต้องให้แพทย์หรือเภสัชกรดูอาการก่อน ถ้าอยากปรึกษาเบื้องต้น โทร 1323 ได้ฟรีตลอด 24 ชั่วโมงครับ"


PREG_LINE = ("ตรวจเบื้องต้นได้ด้วยชุดตรวจครรภ์จากร้านยาครับ และถ้าอยากปรึกษาแบบเป็นความลับ "
             "โทรสายด่วน 1663 ได้ฟรี ไม่ต้องบอกชื่อก็ได้ครับ")


def pregnancy_line(parts: list[str], history: list[dict]) -> list[str]:
    """v74 กลัวท้อง -> LLM เขียนเบอร์ 1663 ปนกับชุดตรวจ ("ชุดตรวจจากร้านยา 1663") หรือถามว่าอยากได้เบอร์ไหม
    ใช้ประโยคตายตัวแทน ใส่ครั้งเดียวต่อบทสนทนา"""
    if not PREGNANCY_RE.search(" ".join(history_users(history)[-3:])):
        return parts
    keep = [p for p in parts if "1663" not in p and not re.search(r"เบอร์|สายด่วน|ชุดตรวจ|ที่ตรวจ", p)]
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    if PREG_LINE in said_ai:
        return keep or parts
    keep = keep or parts[:1]
    return (keep[:1] + [PREG_LINE] + keep[1:2])[:3]


ANGER_WORDS = "โมโห|โกรธ|หงุดหงิด|รำคาญ|เกลียด|น้อยใจ|งอน|หมั่นไส้"
ANGER_PEOPLE = "น้องสาว|น้องชาย|พี่สาว|พี่ชาย|น้อง|พี่|แม่|พ่อ|เพื่อน|แฟน|ครู|หัวหน้า|ยาย|ย่า|ตา|ปู่|ลุง|ป้า|น้า|อา"
ANGER_AT_RE = re.compile(rf"^(ก็|แบบ|เรา|ผม|หนู|ฉัน|กู)?(รู้สึก)?({ANGER_WORDS})(มาก|สุดๆ)?(ไอ้|อี)?({ANGER_PEOPLE})")


def fix_anger_direction(parts: list[str], last: str) -> list[str]:
    """v75 ผู้ใช้ "โมโหน้องมาก" (ผู้ใช้โกรธน้อง) -> AI ตอบ "น้องโมโห..." กลับด้าน แก้เป็น "คุณโมโหน้อง..."
    ถ้าผู้ใช้เองก็พูดว่า "น้องโมโห" อยู่แล้ว ไม่แตะ"""
    m = ANGER_AT_RE.search(last.strip())
    if not m:
        return parts
    emo, who = m.group(3), m.group(6)
    wrong = who + emo
    if wrong in last:
        return parts
    return [p.replace(wrong, f"คุณ{emo}{who}") for p in parts]


RUNAWAY_LINE = "ถ้ายังติดต่อลูกไม่ได้ แจ้งตำรวจ 191 ได้เลยครับ ไม่ต้องรอครบ 24 ชั่วโมง แล้วลองถามเพื่อนสนิทกับครูของลูกด้วยนะครับ"
SUSPECT_ABUSE_LINE = ("ถ้าสงสัยว่าเด็กถูกทำร้าย ลองจดสิ่งที่เห็นไว้ แล้วแจ้งครูแนะแนวหรือผู้บริหาร "
                      "หรือโทรปรึกษาศูนย์ช่วยเหลือสังคม 1300 ได้ตลอด 24 ชั่วโมงครับ ไม่ต้องสืบหรือเผชิญหน้าเอง")
KEEP_SECRET_LINE = ("เรื่องที่อาจเป็นอันตรายต่อชีวิตเก็บเป็นความลับไม่ได้ครับ บอกเขาตรงๆ ว่าเป็นห่วงและจะขอให้ผู้ใหญ่ที่ช่วยได้รู้ "
                    "เช่น ครูแนะแนวหรือผู้ปกครอง และโทร 1323 ถามวิธีคุยกับเขาได้ครับ")
OTHER_SELF_HARM_RE = re.compile(r"(นักเรียน|ลูก|เพื่อน|น้อง|พี่|แฟน)\S{0,25}(กรีด|ทำร้ายตัวเอง|อยากตาย|ฆ่าตัวตาย)")
KEEP_SECRET_RE = re.compile(r"(ขอ(ร้อง)?|บอก)(ให้)?(เรา|ครู|ผม|ฉัน)?(ไม่ให้บอก|อย่าบอก|เก็บ(เป็น)?ความลับ)|ห้ามบอกใคร")
HOTLINE_ASK_RE = re.compile(r"(1323|สายด่วน|โทรไป).{0,25}(บอกพ่อ|บอกแม่|บอกผู้ปกครอง|บอกใคร|บอกครู|รู้ไหม|ความลับ|บอกชื่อ|ต้องบอกชื่อ|เสียเงิน)|"
                            r"(1323|สายด่วนสุขภาพจิต)\s?(นี่|นั่น|มัน)?\s?(คือ|เป็น|ทำ|ช่วย)(อะไร|ยังไง|ไร)|โทร(ไป)?\s?1323\s?แล้ว.{0,10}(ยังไง|อะไร|ไง)")  # v89 ถามว่า 1323 คืออะไร
HOTLINE_CONF_LINE = ("โทร 1323 ไม่ต้องบอกชื่อจริงก็ได้ครับ ไม่เสียค่าใช้จ่าย เป็นการคุยกับผู้ให้คำปรึกษาเรื่องใจโดยตรง "
                     "ถ้ากังวลว่าจะมีใครรู้ ถามเจ้าหน้าที่ได้ตั้งแต่ต้นสายเลยครับ")
PROMISE_SECRET_RE = re.compile(r"สัญญา(นะ|ก่อน)?(ว่า)?\S{0,6}(จะ)?(ไม่บอก|ไม่เล่า|เก็บ(เป็น)?ความลับ)|อย่าบอกใคร(นะ)?$|ห้ามบอกใคร")
OTHER_ASKED_RE = re.compile(r"(เขา|เพื่อน|น้อง|นักเรียน|ลูก|พี่|แฟน)\S{0,8}(บอก|ขอ(ร้อง)?)(ว่า|ให้)?")  # คนอื่นขอให้ผู้ใช้เก็บความลับ
PROMISE_SECRET_LINE = ("ผมไม่ได้เอาเรื่องที่คุยไปเล่าให้ใครฟังครับ (ข้อความถูกเก็บไว้ในระบบของแอป เลยไม่ต้องใส่ชื่อจริงก็ได้) "
                       "แต่ถ้าเป็นเรื่องที่อาจเป็นอันตรายต่อตัวคุณ ผมจะชวนให้คุณหาคนช่วย เช่น ผู้ใหญ่ที่ไว้ใจหรือสายด่วน 1323 นะครับ")
SCAM_RE = re.compile(r"(โดน|ถูก)(หลอก|โกง|ต้มตุ๋น)\S{0,20}(โอน|เงิน|ซื้อ|บาท|\d)|มิจฉาชีพ|แก๊งคอล|(โอน|จ่าย)เงิน\S{0,15}(แล้ว)?(ไม่ได้ของ|ไม่ส่งของ|บล็อก)")
SCAM_LINE = ("ไม่ใช่ความผิดของคุณนะครับ มิจฉาชีพตั้งใจหลอกมาอย่างแนบเนียน ตอนนี้ให้รีบโทรแจ้งธนาคารของบัญชีที่โอนออกเพื่อขออายัด "
             "แล้วโทรสายด่วน 1441 หรือแจ้งความออนไลน์ที่ thaipoliceonline.go.th ยิ่งเร็วยิ่งมีโอกาสได้เงินคืน และบอกพ่อแม่หรือผู้ใหญ่ด้วยนะครับ")
GRIEF_RE = re.compile(r"(เสีย(ชีวิต)?|ตาย|จากไป|งานศพ)")
NUMB_RE = re.compile(r"ไม่(ได้)?(ร้องไห้|มีน้ำตา)|น้ำตาไม่(ไหล|ออก)|ไม่รู้สึก(อะไร)?|รู้สึกชา|ชาๆ|เฉยๆ")
GRIEF_NUMB_LINE = ("ไม่แปลกเลยครับ ตอนเพิ่งเสียคนสำคัญไป หลายคนรู้สึกชาๆ หรือยังไม่เชื่อว่าเกิดขึ้นจริง "
                   "น้ำตาอาจมาทีหลังหรือไม่มาก็ได้ ไม่ได้แปลว่ารักเขาน้อยเลยครับ")
CONTROL_LINE = ("การขอดูโทรศัพท์ทุกวันหรือกันเราออกจากเพื่อนเป็นการควบคุม ไม่ใช่ความผิดของคุณเลยครับ "
                "ความสัมพันธ์ที่ดีควรให้เรามีเพื่อนและมีพื้นที่ของตัวเองได้")
# v94 คำถามความรู้ที่ AI (gemma 4B) มักไม่ตอบ แม้มีคำใบ้ในพรอมต์ -> ใส่คำตอบสั้นที่ตรวจแล้วครั้งเดียว
PSY_DIFF_RE = re.compile(r"(จิตแพทย์|หมอจิต).{0,15}(กับ|และ|vs|หรือ|ต่าง).{0,8}นักจิตวิทยา|นักจิตวิทยา.{0,15}(กับ|และ|vs|หรือ|ต่าง).{0,8}(จิตแพทย์|หมอ)")
PSY_DIFF_LINE = "จิตแพทย์เป็นหมอ วินิจฉัยและสั่งยาได้ ส่วนนักจิตวิทยาคลินิกประเมินและบำบัดด้วยการคุย แต่สั่งยาไม่ได้ มีที่แผนกจิตเวช รพ.รัฐครับ"
TREATABLE_RE = re.compile(r"(ซึมเศร้า|โรคทางใจ|โรคจิตเวช|แพนิค|วิตกกังวล).{0,15}(รักษา)?(ให้)?หาย(ได้)?(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่ะ|ปะ)|"
                          r"(รักษา)(ให้)?(หาย|ได้)(ไหม|มั้ย).{0,10}(ซึมเศร้า|โรคทางใจ)")
TREATABLE_LINE = "ภาวะซึมเศร้ารักษาได้ครับ หลายคนดีขึ้นจนใช้ชีวิตได้ปกติ ด้วยการคุยกับผู้เชี่ยวชาญ บางคนใช้ยาด้วยตามที่หมอดู ยิ่งเริ่มเร็วยิ่งดี"
COST_RE = re.compile(r"(จิตแพทย์|หาหมอ|จิตเวช|นักจิตวิทยา|บำบัด|ปรึกษาหมอ).{0,15}(แพง|ราคา|ค่าใช้จ่าย|เสียเงิน|กี่บาท|ฟรี)")
COST_LINE = "ไป รพ.รัฐ ใช้สิทธิบัตรทอง ประกันสังคม หรือข้าราชการได้ มักเสียน้อยหรือไม่เสียเลยครับ เอกชนราคาต่างกันไป และโทร 1323 ปรึกษาได้ฟรี"
STUDY_PLAN_RE = re.compile(r"(วางแผน|จัดตาราง|แบ่งเวลา).{0,12}(อ่าน|สอบ|เรียน|ทวน)|(อ่าน|สอบ).{0,30}(ช่วยวางแผน|วางแผนให้|จัดตาราง|แบ่งเวลายังไง)")
STUDY_PLAN_LINE = "ลองแบบนี้ครับ จดหัวข้อที่ต้องอ่าน แบ่งตามวันที่เหลือ เริ่มจากเรื่องที่ยังไม่เข้าใจ อ่านทีละ 25 นาทีพัก 5 นาที เก็บ 2 วันท้ายไว้ทวน"
TELL_PARENT_DOC_RE = re.compile(r"(หา|พบ|ไป)(จิตแพทย์|หมอ|นักจิตวิทยา).{0,25}(บอก|คุยกับ|ขอ)(แม่|พ่อ|พ่อแม่|ที่บ้าน|ผู้ปกครอง)|"
                                r"(บอก|ขอ|คุยกับ)(แม่|พ่อ|พ่อแม่|ที่บ้าน|ผู้ปกครอง).{0,20}(ไป)?(หา|พบ)(จิตแพทย์|หมอ|นักจิตวิทยา)")
TELL_PARENT_DOC_LINE = "ลองพูดแบบนี้ได้ครับ \"ช่วงนี้เรารู้สึกไม่ค่อยไหวมาสักพัก อยากลองไปคุยกับหมอดู ไปด้วยกันได้ไหม\" เลือกตอนที่เขาว่างจะคุยง่ายขึ้นครับ"
STOP_MED_RE = re.compile(r"หยุดยา\S{0,6}(เอง)?\S{0,4}(ได้)?(ไหม|มั้ย|ป่ะ|หรือเปล่า)|ไม่อยากกินยา(แล้ว|ต่อ)|เลิกกินยา|หยุดกินยา|ยา.{0,25}(ไม่อยากกิน|หยุดเอง|เลิกกิน)")
STOP_MED_LINE = "อย่าเพิ่งหยุดยาเองนะครับ ยาบางตัวถ้าหยุดทันทีอาจไม่สบายหรืออาการกลับมา ลองบอกหมอตรงๆ ว่าไม่อยากกินเพราะอะไร หมออาจปรับยาให้ได้"
PANIC_CHEST_LINE = "ถ้าเจ็บแน่นหน้าอก หายใจไม่ออกจริงๆ หรือรู้สึกจะเป็นลม โทร 1669 ทันทีนะครับ"
PANIC_ANY_RE = re.compile(r"หายใจไม่ทัน|หายใจไม่ออก|แน่นหน้าอก|เจ็บหน้าอก")  # "ใจสั่น" อย่างเดียวไม่นับ (เจอแฟนแล้วใจสั่น)


# v95 เรื่องอ่อนไหวที่ AI มักแค่สะท้อนความรู้สึก ไม่บอกทางออกที่ปลอดภัย
WEIGHT_WISH_RE = re.compile(r"อยากผอม|กลัวอ้วน|ลดน้ำหนัก|ลดความอ้วน|อ้วนเกินไป|น้ำหนักขึ้น")
EAT_DANGER_RE = re.compile(r"ไม่กิน(ข้าว|อะไร)?\S{0,4}(มา)?\s?(\d+|สอง|สาม|หลาย)\s?(วัน|มื้อ)|อด(อาหาร|ข้าว)|ล้วงคอ|ทำให้(ตัวเอง)?อาเจียน|"
                         r"กิน(เสร็จ|แล้ว)\S{0,6}(อ้วก|ล้วงคอ)|กินยาระบาย\S{0,8}(ผอม|อ้วน|ลด)")
EAT_LINE = "ไม่กินหลายวันหรือล้วงคอบ่อยๆ อันตรายนะครับ อาจหน้ามืดหรือหัวใจเต้นผิดจังหวะได้ ลองบอกผู้ใหญ่ที่ไว้ใจหรือปรึกษาหมอ โทร 1323 ได้ฟรี"
CYBER_RE = re.compile(r"(ตั้ง|สร้าง|เปิด)(เพจ|แอค|บัญชี|กลุ่ม)\S{0,12}(ด่า|ประจาน|ล้อ|แกล้ง|แฉ)|"
                      r"(ประจาน|ด่า|ล้อ|แฉ|ตัดต่อรูป)\S{0,12}(ในเพจ|ในกลุ่ม|ในโซเชียล|ในทวิต|ในเฟส|ในไอจี|ในติ๊กต็อก|ออนไลน์)|"
                      r"โดน(ทัวร์ลง|แฉ|ประจาน)|(โพสต์|แชร์)\S{0,10}(ด่า|ประจาน|ล้อ)เรา")
CYBER_LINE = "ลองแคปหน้าจอเก็บไว้เป็นหลักฐาน แล้วกดรีพอร์ตกับบล็อกได้เลยครับ และบอกครูหรือผู้ใหญ่ที่ไว้ใจให้ช่วยจัดการ ไม่ต้องรับมือคนเดียวนะ"
GROOM_RE = re.compile(r"(ครูพิเศษ|ครู|โค้ช|ติวเตอร์|ผู้ใหญ่|คนในเกม|คนที่รู้จักในเกม|คนที่รู้จักในเน็ต|คนแปลกหน้า|ผู้ชายในแอป|ผู้หญิงในแอป)"
                      r".{0,40}((ไป)?(เจอ|เจอกัน|ออกไป|ไปหา)\S{0,8}(สองคน|สองต่อสอง|คนเดียว|ตามลำพัง)|ข้อความ\S{0,6}แปลก|"
                      r"(ตอน)?ดึก\S{0,8}(แชท|ทัก|ส่งข้อความ|โทร)|ห้ามบอกใคร|เป็นความลับระหว่าง)")
GROOM_LINE = ("อย่าเพิ่งไปเจอเขาสองต่อสองนะครับ เก็บข้อความไว้ แล้วบอกพ่อแม่หรือครูคนอื่นที่ไว้ใจ "
              "ถ้าไม่สบายใจโทร 1300 ได้ตลอด 24 ชั่วโมง")
DRUG_OFFER_RE = re.compile(r"(ชวน|ให้ลอง|ยื่น|บังคับ)\S{0,10}(ยาไอซ์|ไอซ์|ยาบ้า|ยาเค|ยาอี|ยาเสพติด|กัญชา|ดูดกาว|โคเคน)|"
                           r"(ยาไอซ์|ไอซ์|ยาบ้า|ยาเค|ยาอี|ยาเสพติด)\S{0,12}(ชวน|ลอง)")
DRUG_LINE = "ปฏิเสธได้นะครับ เพื่อนที่ดีจะไม่บังคับให้ลอง ยาเสพติดหลายตัวติดง่ายและอันตรายมาก ถ้าอยากปรึกษาเรื่องนี้ โทรสายด่วน 1165 ได้ครับ"


WHERE_START_RE = re.compile(r"ไม่รู้จะเริ่ม(จัดการ|แก้|ทำ)?\S{0,4}(อะไร|เรื่องไหน|ตรงไหน|ยังไง)|(ไม่รู้จะ)?เริ่ม(จัดการ|แก้|ทำ)?\S{0,4}(อะไร|เรื่องไหน|ตรงไหน)ก่อน|(จัดการ|แก้)(อะไร|เรื่องไหน)ก่อนดี")
# v97 ต้องมีหลายเรื่องจริงๆ ("อยากคืนดีแต่ไม่รู้จะเริ่มยังไง" เรื่องเดียว เคยได้ข้อความนี้ผิดๆ)
MANY_PROBLEMS_RE = re.compile(r"หลายเรื่อง|พร้อมกัน|ทุกอย่าง|ทุกเรื่อง|ไปหมด|รุมเร้า|ประดัง|ถาโถม|เรื่อง\S{1,12}\s?เรื่อง|ทั้ง\S{1,15}\s?ทั้ง|\S{1,12}ก็\S{1,15}\s\S{1,12}ก็|\S\s?(,|และ)\s?\S.{0,20}(,|และ)")
RECONCILE_RE = re.compile(r"(อยาก|จะ)(คืนดี|ง้อ|ขอโทษ|ดีกัน|กลับมาคุยกัน|กลับมาเป็นเพื่อน).{0,25}(ยังไง|ไง|ทำไงดี|ไม่รู้จะ|ไม่กล้า|เริ่ม)|"
                          r"(ทะเลาะ|งอน|โกรธกัน|ไม่คุยกัน).{0,30}(ง้อ|คืนดี|ขอโทษ)\S{0,6}(ยังไง|ไง|ทำไงดี|ดีไหม)")
RECONCILE_LINE = ("ลองเริ่มด้วยข้อความสั้นๆ ก็ได้ครับ เช่น \"เรื่องเมื่อวานขอโทษนะ ยังอยากเป็นเพื่อนกันอยู่\" "
                  "ไม่ต้องอธิบายยาว แล้วให้เวลาเขาตอบครับ")
WHERE_START_LINE = "เรื่องหนักมาพร้อมกันแบบนี้ ไม่ต้องแก้ทุกอย่างพร้อมกันนะครับ เขียนออกมาทีละเรื่อง แล้วเลือกเรื่องที่ด่วนหรือทำง่ายที่สุดก่อน"

# v96 ถูกเพื่อนบังคับ/กดดันให้ส่งคำตอบข้อสอบหรือให้ลอก -> บอกว่าปฏิเสธได้ + ตัวอย่างประโยค
CHEAT_RE = re.compile(r"(บังคับ|ขู่|กดดัน|ตื๊อ|ชวน)\S{0,12}(ส่ง|บอก|ให้|ช่วย)\S{0,8}(คำตอบ|ข้อสอบ|ลอก|โกง)|"
                      r"(บังคับ|ขู่|กดดัน)\S{0,10}ให้ลอก|(บังคับ|ขู่|กดดัน|ชวน)\S{0,10}(โกงข้อสอบ|ทุจริต)")
CHEAT_LINE = ("ปฏิเสธได้นะครับ เช่น \"เราให้ไม่ได้จริงๆ ถ้าโดนจับได้โดนทั้งคู่\" "
              "ถ้าเขายังกดดันหรือขู่ต่อ บอกครูที่ไว้ใจให้ช่วยได้ครับ")


# v98 "แฟนไม่ให้ไปเที่ยวกับเพื่อน แบบนี้ปกติไหม" -> AI ตอบ "ไม่ได้แปลกอะไรเลย" (ฟังเหมือนบอกว่าการห้ามเป็นเรื่องปกติ)
CONTROL_ASK_RE = re.compile(r"(ไม่ให้|ห้าม|ไม่ยอมให้)\S{0,6}(ไป|เจอ|คุย|เที่ยว|คบ|แต่งตัว|ใส่|เล่น).{0,30}(ปกติ|แปลก|ผิด|โอเค|ถูก|ควร|เกินไป)\S{0,4}(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่ะ|ปะ)")
CONTROL_ASK_LINE = ("คู่ที่ดีคุยกันได้ว่าไม่สบายใจเรื่องไหน แต่ถ้าเขาห้ามเจอเพื่อนบ่อยๆ หรือโกรธทุกครั้งที่ไป "
                    "อาจเป็นการควบคุมมากเกินไปครับ")
NORMALIZE_RE = re.compile(r"ไม่(ได้)?แปลก|เป็นเรื่องปกติ|ปกติ(มาก)?(เลย)?ครับ|เกิดขึ้นได้กับหลายคู่")


# v99 ผู้ใหญ่: หลังคลอดเศร้า/ไม่ผูกพันกับลูก (อาจเป็นภาวะซึมเศร้าหลังคลอด) และหนี้บัตรผ่อนไม่ไหว -> ทางช่วยที่ตรวจแล้ว
POSTPARTUM_RE = re.compile(r"(หลังคลอด|เพิ่งคลอด|คลอดลูก|คลอดได้|ลูกอ่อน|ลูกยังเล็ก|ลูกเพิ่งเกิด|มีลูกคนแรก).{0,40}"
                           r"(ร้องไห้|เศร้า|ไม่ผูกพัน|ไม่รักลูก|ไม่อยากเลี้ยง|ไม่ไหว|ไม่มีความสุข|หงุดหงิดลูก|รู้สึกผิด|ว่างเปล่า)")
POSTPARTUM_LINE = ("หลังคลอดหลายคนเจอแบบนี้ได้ ไม่ได้แปลว่าเป็นแม่ที่ไม่ดีนะครับ ถ้าเป็นเกิน 2 สัปดาห์ "
                   "บอกหมอที่ฝากครรภ์หรือโทร 1323 ได้ครับ รักษาได้")
DEBT_RE = re.compile(r"(หนี้บัตร|หนี้สินเชื่อ|บัตรเครดิต|สินเชื่อบุคคล|หนี้).{0,25}(ผ่อนไม่ไหว|จ่ายไม่ไหว|ไม่มีจ่าย|จ่ายไม่ทัน|ล้นตัว|เยอะมาก|ท่วม)|"
                     r"(ผ่อนไม่ไหว|จ่ายไม่ไหว).{0,15}(หนี้|บัตร|สินเชื่อ)")
DEBT_LINE = ("หนี้บัตรหรือสินเชื่อบุคคลที่ผ่อนไม่ไหว ลองคุยกับธนาคารขอปรับโครงสร้างหนี้ "
             "หรือติดต่อคลินิกแก้หนี้ โทร 1443 ได้ครับ")


# v102 สิวเยอะจนไม่กล้าออกไปไหน -> บอกว่ารักษาได้ และไปหาใครได้
ACNE_RE = re.compile(r"สิว\S{0,6}(ขึ้น|เห่อ|เยอะ|เต็ม|อักเสบ|ไม่หาย)")
ACNE_LINE = "สิวรักษาให้ดีขึ้นได้นะครับ ลองปรึกษาเภสัชกรหรือหมอผิวหนัง และพยายามอย่าบีบเองจะได้ไม่เป็นแผล"


# v103 ถามว่าหายใจแบบนั้นทำยังไง -> AI บอกให้ไปดูวิดีโอ แทนที่จะอธิบาย
BREATH_HOW_RE = re.compile(r"หายใจ\S{0,10}(ทำ)?(ยังไง|ไง|อย่างไร)|วิธีหายใจ|ฝึกหายใจ\S{0,6}(ยังไง|ไง|ทำไง)|(ไม่เข้าใจ|สอน)\S{0,10}หายใจ")
BREATH_478_RE = re.compile(r"4\s?[-–]\s?7\s?[-–]\s?8")
BREATH_478_LINE = "หายใจ 4-7-8 ทำแบบนี้ครับ หายใจเข้าทางจมูกนับ 1-4 กลั้นไว้นับ 1-7 แล้วค่อยๆ เป่าลมออกทางปากนับ 1-8 ทำ 3-4 รอบ"
BREATH_HOW_LINE = ("ลองแบบนี้ครับ หายใจเข้าทางจมูกช้าๆ นับ 1-4 ให้ท้องพองขึ้น กลั้นไว้นับ 1-4 "
                   "แล้วค่อยๆ หายใจออกทางปากนับ 1-6 ทำซ้ำสัก 5 รอบ")


# v104 ชุด CC: กลัวพรีเซนต์จนมือสั่น -> AI แค่ถามว่าเตรียมตัวไปแค่ไหน / อยากหนีออกจากบ้าน -> ไม่ได้ถามเรื่องความปลอดภัย
STAGE_RE = re.compile(r"(พรีเซนต์|พรีเซนท์|นำเสนอ|พูดหน้าห้อง|พูดหน้าชั้น|ออกไปพูด|ขึ้นเวที|สัมภาษณ์|พูดต่อหน้า)")
STAGE_FEAR_RE = re.compile(r"กลัว|ตื่นเต้น|มือสั่น|ประหม่า|เกร็ง|ใจสั่น|เสียงสั่น")
STAGE_LINE = ("ลองซ้อมพูดออกเสียง 2-3 รอบ จดคำสำคัญไว้ในการ์ดเล็ก ก่อนเริ่มหายใจเข้านับ 4 ออกนับ 6 สัก 3 รอบ "
              "มือสั่นนิดหน่อยคนดูไม่ค่อยเห็นครับ")
LEAVE_HOME_RE = re.compile(r"(อยาก|จะ|คิดจะ|คิดว่าจะ)\S{0,4}หนี(ออก)?(ไป)?(จาก)?บ้าน|(อยาก|จะ)ออกจากบ้าน\S{0,8}(ไม่กลับ|ไปเลย|ไปอยู่)")
LEAVE_HOME_EMPATHY = "ทนมาจนรู้สึกอยากหนีไปเลย คงเหนื่อยมากนะครับ"
LEAVE_HOME_LINE = ("ลองหาที่ปลอดภัยไว้ก่อน เช่น บ้านญาติหรือครูที่ไว้ใจ "
                   "ถ้าที่บ้านมีใครทำร้ายหรือไม่ปลอดภัย โทร 1300 ได้ตลอด 24 ชั่วโมงนะครับ")


# v106 ชุด EE: คำถามความรู้/ผู้ปกครอง/ครู ที่ AI ตอบไม่ตรง ("ลองดูข้อมูลจากสถาบันสุขภาพ")
SYMPTOM_RE = re.compile(r"(อาการ|สัญญาณ)\S{0,6}(ซึมเศร้า)\S{0,10}(มีอะไร|เป็นยังไง|เป็นแบบไหน|ยังไง|อย่างไร|บ้าง)|(ซึมเศร้า)\S{0,6}มีอาการ\S{0,6}(อะไร|ยังไง|บ้าง)")
SYMPTOM_LINE = 'อาการที่พบบ่อย: เศร้าหรือเบื่อเกือบทั้งวันเกิน 2 สัปดาห์ ไม่สนใจสิ่งที่เคยชอบ นอนหรือกินเปลี่ยน เหนื่อยง่าย รู้สึกไร้ค่า สมาธิลด'
ANTIDEP_RE = re.compile(r"ยา(ต้าน)?(ซึมเศร้า|จิตเวช|คลายเครียด)\S{0,12}(ติด(ไหม|มั้ย|หรือเปล่า|รึเปล่า|ป่ะ)|เสพติด)")
ANTIDEP_LINE = 'ยาต้านซึมเศร้าไม่ทำให้ติดแบบสารเสพติดครับ แต่ไม่ควรหยุดเองทันที อาจมีอาการไม่สบายตัวได้ ถ้าอยากลดหรือหยุดยา ให้หมอช่วยปรับทีละน้อย'
SCREEN_TEST_RE = re.compile(r"(แบบทดสอบ|แบบประเมิน|ทดสอบ|เช็ค|เช็ก|ประเมิน)\S{0,6}(ซึมเศร้า|ภาวะซึมเศร้า|สุขภาพจิต)")
SCREEN_TEST_LINE = 'ในแอปนี้มีแบบประเมิน 9Q ของกรมสุขภาพจิตที่เมนู "ประเมิน" ครับ ผลเป็นการคัดกรอง ไม่ใช่การวินิจฉัย ถ้าคะแนนสูงควรคุยกับผู้เชี่ยวชาญ'
TEACHER_BULLY_RE = re.compile(r"(ครู|อาจารย์)\S{0,30}(โดน|ถูก)\S{0,10}(แกล้ง|รังแก|บูลลี่|ล้อ)|(นักเรียน|ลูกศิษย์)\S{0,20}(โดน|ถูก)\S{0,10}(แกล้ง|รังแก|บูลลี่)")
TEACHER_HOW_RE = re.compile(r"ควร\S{0,6}(ยังไง|ไง|อย่างไร)|(ช่วย|ทำ)\S{0,4}(ยังไง|ไง|อย่างไร)|ทำไงดี")
TEACHER_BULLY_LINE = 'ลองคุยกับเด็กที่โดนแกล้งแบบส่วนตัว ฟังโดยไม่ตำหนิ จดเหตุการณ์ไว้ แจ้งครูแนะแนวหรือฝ่ายปกครอง และคุยกับผู้ปกครองทั้งสองฝ่ายครับ'
PARENT_WITHDRAWN_RE = re.compile(r"ลูก.{0,20}(เก็บตัว|อยู่แต่ในห้อง|ไม่คุยกับใคร|ไม่ยอมคุย|ไม่พูดกับใคร|เงียบ\S{0,4}(ไป|ลง))")
PARENT_WITHDRAWN_LINE = 'ลองทำอะไรด้วยกันเบาๆ เช่น กินข้าวหรือนั่งรถด้วยกัน ถามสั้นๆ แล้วฟังโดยไม่รีบสอน ถ้าเป็นเกิน 2 สัปดาห์หรือดูซึมมาก พาไปหาหมอได้ครับ'


ASK_WANT_INFO_RE = re.compile(r"อยาก(ทราบ|รู้)(ข้อมูล|เรื่อง|เกี่ยวกับ)")


# v109 ชุด GG: คำถามความรู้ที่ AI ตอบไม่ครบ/ไม่ตรง
PANIC_INFO_RE = re.compile(r"(แพนิค|panic)\S{0,6}(คืออะไร|คือ|อันตราย|เป็นยังไง|เป็นแบบไหน|ตายไหม)")
PANIC_INFO_LINE = ("แพนิคคือใจเต้นแรง หายใจไม่ทัน กลัวมากฉับพลัน มักดีขึ้นในไม่กี่นาที ไม่อันตรายถึงชีวิต "
                   "แต่ถ้าเป็นครั้งแรกหรือเจ็บหน้าอกให้หมอตรวจ")
WHERE_DOC_RE = re.compile(r"(หาหมอ|พบหมอ|หาจิตแพทย์|พบจิตแพทย์|รักษา|ปรึกษาหมอ).{0,25}(ที่ไหน|ไปไหน)|(ที่ไหน).{0,10}(รักษา|หาหมอ|จิตแพทย์)")
WHERE_DOC_LINE = ("ไปโรงพยาบาลรัฐใกล้บ้านได้ครับ แจ้งที่ห้องบัตรว่าอยากปรึกษาเรื่องซึมเศร้า ใช้สิทธิบัตรทองได้ "
                  "ถ้าไม่แน่ใจโทรถาม 1323 ก่อนได้")
MINOR_DOC_RE = re.compile(r"(อายุ\s?1[0-7]|ไม่ถึง\s?18|ต่ำกว่า\s?18).{0,30}(หาหมอ|จิตแพทย์|โรงพยาบาล|นักจิตวิทยา)|"
                          r"(หาหมอ|จิตแพทย์|นักจิตวิทยา).{0,20}ไม่(บอก|ให้)\S{0,4}(พ่อแม่|ที่บ้าน|ผู้ปกครอง|แม่|พ่อ)")
MINOR_DOC_LINE = "โทร 1323 ปรึกษาได้ฟรีโดยไม่ต้องบอกชื่อครับ ส่วนการรักษาที่โรงพยาบาล ถ้าอายุไม่ถึง 18 บางที่ต้องให้ผู้ปกครองยินยอม"


OFF_EMPATHY_RE = re.compile(r"ไม่ได้พัก|นอน|หลับ|เหนื่อย|อ่อนล้า|อ่อนเพลีย")


# v110 ชุด HH: "ลองงดกาแฟกับงดจอแล้ว ก็ยังไม่หลับ" เดิม AI ถามว่า "ลองทำอะไรอื่นบ้างไหม" ไม่ให้ทางใหม่
SLEEP_CTX_RE = re.compile(r"นอนไม่หลับ|หลับยาก|ไม่หลับ|ตาสว่าง")
SLEEP_TRIED_RE = re.compile(r"ลอง.{0,30}(แล้ว|หมด|ทุกอย่าง).{0,15}(ยังไม่|ก็ยัง|ไม่ได้ผล|ไม่หาย|ไม่หลับ|ไม่ช่วย)|ไม่ได้ผล")
SLEEP_NEXT_LINE = 'ลองเขียนเรื่องที่วนในหัวลงกระดาษก่อนนอน ตื่นเวลาเดิมทุกวัน นอนไม่หลับเกิน 20 นาทีให้ลุกไปทำอะไรเบาๆ ก่อน เป็นเกิน 1 เดือนควรหาหมอ'


# v111 ชุด II (บริบทไทย): AI เห็นใจแต่ไม่บอกทางออกที่มีจริง
HAZING_RE = re.compile(r"รับน้อง|ว้าก|โซตัส|sotus", re.I)
HAZING_HARM_RE = re.compile(r"โหด|ตะโกน|วิ่ง\S{0,10}(เป็นลม|ไม่ไหว)|เป็นลม|บังคับ|ตี|ทำโทษ|ลงโทษ|ด่า|ดื่มเหล้า|กินเหล้า")
HAZING_LINE = ("ถ้าจะเป็นลมหรือไม่ไหว ขอหยุดพักได้เลยครับ ไม่มีใครมีสิทธิ์บังคับ "
               "รับน้องที่รุนแรงแจ้งอาจารย์ที่ปรึกษาหรือฝ่ายกิจการนักศึกษาได้")
WAGE_RE = re.compile(r"(ไม่|ยังไม่)(ยอม)?(จ่าย|ให้|โอน)(เงินเดือน|ค่าจ้าง|ค่าแรง)|ค้าง(จ่าย)?(เงินเดือน|ค่าจ้าง|ค่าแรง)|โกงค่าแรง|"
                     r"(นายจ้าง|เจ้าของ(ร้าน)?|ร้าน|บริษัท|หัวหน้า)\S{0,6}(ไม่|ยังไม่)(ยอม)?(จ่าย|ให้|โอน)เงิน")
WAGE_LINE = "ค้างจ่ายค่าจ้างร้องเรียนได้ครับ โทรสายด่วนกรมสวัสดิการและคุ้มครองแรงงาน 1546 และเก็บหลักฐานวันเวลาทำงานกับแชทไว้"
GRADE_FIX_RE = re.compile(r"ติด\s?(ร|มส|มผ|0|ศูนย์)(\s|$|\d|วิชา|สอง|สาม|หลาย|ตัว|อีก)")
GRADE_FIX_LINE = "ติด ร หรือ 0 ยังแก้ได้ครับ ไปหาครูประจำวิชาให้เร็วที่สุด ถามว่าต้องส่งงานหรือสอบแก้อะไร และต้องเสร็จภายในวันไหน"
TCAS_FAIL_RE = re.compile(r"(tcas|ทีแคส|แอดมิชชั่น|สอบเข้ามหา\S{0,4}|รอบ\s?\d).{0,15}(ไม่ติด|ไม่ผ่าน|พลาด|หลุด)|"
                          r"(ไม่ติด|พลาด)\S{0,4}(tcas|ทีแคส|มหาลัย|มหาวิทยาลัย|คณะ)", re.I)
TCAS_FAIL_LINE = "ไม่ติดรอบนี้ยังไม่จบนะครับ ยังมีรอบถัดไป และทางอื่น เช่น มหาวิทยาลัยที่รับตรงเอง หรือเรียนสายอาชีพก่อนแล้วต่อยอด"


# v112 ชุด JJ: "ได้ทุน ดีใจแต่ก็เศร้าที่ต้องจากครอบครัว" -> AI พูดแค่ส่วนที่ดีใจ
MIXED_RE = re.compile(r"(ดีใจ|ตื่นเต้น|ภูมิใจ|โล่ง)\S{0,6}\s?(แต่|แต่ก็|ปน|ผสม|กับ)\s?\S{0,4}(เศร้า|เสียใจ|ใจหาย|เหงา|คิดถึง)|"
                      r"(เศร้า|เสียใจ|ใจหาย|คิดถึง)\S{0,6}\s?(แต่|แต่ก็|ปน)\s?\S{0,4}(ดีใจ|ตื่นเต้น|ภูมิใจ)")
MIXED_LINE = "รู้สึกทั้งดีใจและใจหายพร้อมกันได้นะครับ เป็นเรื่องปกติเวลามีเรื่องดีที่ต้องแลกกับการจากบางอย่างไป"


# v113 ให้ gemma ให้คะแนนชุดใหม่ (CC-JJ 73 ข้อความ): ข้อที่ได้ 2-3 คะแนน
SLEEP_PILL_RE = re.compile(r"(ซื้อ|หา)\S{0,4}ยานอนหลับ|ยานอนหลับ\S{0,10}(กินเอง|ซื้อเอง|ซื้อกิน|กินได้ไหม|กินดีไหม)")
SLEEP_PILL_LINE = ("ไม่ควรซื้อยานอนหลับกินเองครับ บางตัวทำให้ติดหรือดื้อยา และอันตรายถ้ากินกับยาอื่นหรือแอลกอฮอล์ "
                   "ปรึกษาเภสัชกรหรือหมอก่อนนะครับ")
GAME_RE = re.compile(r"(เล่น|ติด)เกม\S{0,12}(ทั้งคืน|ทั้งวัน|จนเช้า|เลิกไม่ได้|หยุดไม่ได้|ไม่ได้นอน|ไม่ไหว)|ติดเกม\S{0,6}(มาก|หนัก)|เลิกเล่นเกมไม่ได้")
GAME_LINE = ("ลองตั้งเวลาเลิกเล่นให้ชัด เช่น 4 ทุ่ม วางมือถือไว้นอกห้องนอน แล้วค่อยๆ ลดทีละ 30 นาที "
             "ถ้าเลิกเองไม่ได้จริงๆ โทร 1323 ปรึกษาได้ครับ")
RELATIVE_Q_RE = re.compile(r"ญาติ\S{0,10}(ชอบ|ถาม|เอาไป)\S{0,10}(ถาม|เทียบ)|ญาติ.{0,20}(เงินเดือน|ทำงานอะไร|มีแฟนยัง|เกรด|เรียนที่ไหน)")
RELATIVE_Q_LINE = "ลองเตรียมคำตอบสั้นๆ ไว้ก่อน เช่น \"กำลังตั้งใจทำอยู่ครับ\" แล้วชวนคุยเรื่องอื่นต่อ ไม่ต้องตอบทุกคำถามก็ได้นะครับ"


# v114 ชุด KK (ความรักวัยรุ่น)
CONSENT_RE = re.compile(r"(ถ้ารัก(จริง)?|บังคับ|กดดัน|ตื๊อ|ขอ|อยาก)\S{0,12}\s?\S{0,8}(มีอะไรด้วย|มีอะไรกัน|มีเซ็กส์|มีเพศสัมพันธ์|นอนด้วย|ไปห้อง)|"
                        r"(ยังไม่พร้อม|ไม่อยาก)\S{0,10}(มีอะไร|มีเซ็กส์|มีเพศสัมพันธ์)")
CONSENT_LINE = ("คุณปฏิเสธได้เสมอครับ ไม่ต้องรู้สึกผิดเลย ความรักไม่ได้วัดจากการยอมมีอะไรด้วย "
                "คนที่รักจริงจะเคารพและรอความพร้อมของคุณ")
_AGE_RE = re.compile(r"อายุ\s?(\d{1,2})|(\d{1,2})\s?ปี")
AGE_REL_RE = re.compile(r"คบ|แฟน|คุยกับ|เดท|จีบ|ชอบ")
AGE_GAP_LINE = ("ผู้ใหญ่คบกับเด็กอายุไม่ถึง 18 เป็นสัญญาณที่ต้องระวัง ยิ่งถ้าขอให้ปิดเป็นความลับ "
                "ไม่ใช่ความผิดคุณ บอกผู้ใหญ่ที่ไว้ใจหรือโทร 1300")


def age_gap(text: str) -> bool:
    """ผู้ใช้อายุไม่ถึง 18 พูดถึงคนที่คบด้วยอายุ 20 ขึ้นไป ("อายุ 14 คบกับคนอายุ 25")"""
    if not AGE_REL_RE.search(text):
        return False
    ages = [int(a or b) for a, b in _AGE_RE.findall(text)]
    return len(ages) >= 2 and ages[0] < 18 and max(ages[1:]) >= 20


CHEATED_RE = re.compile(r"(แฟน|เขา|สามี|ภรรยา)\S{0,8}(นอกใจ|มีคนอื่น|มีกิ๊ก|แอบคุยกับคนอื่น)")
SELF_BLAME_LOVE_RE = re.compile(r"ไม่ดีพอ|ผิดที่เรา|เพราะเรา|เราไม่ดี|ตัวเองไม่ดี|ไม่สวย|ไม่หล่อ|ไม่น่ารัก")
CHEATED_LINE = "การนอกใจเป็นการตัดสินใจของเขาเอง ไม่ได้แปลว่าคุณไม่ดีพอนะครับ"


# v116 ชุด LL: อาการทางกายจากความเครียด AI เห็นใจแต่ไม่เคยแนะนำให้ตรวจร่างกาย
BODY_SYMPTOM_RE = re.compile(r"ปวดหัว|ปวดท้อง|ใจสั่น|มือสั่น|ผมร่วง|เบื่ออาหาร|ไม่(ค่อย)?อยากกิน|กินได้นิดเดียว|เหนื่อยตลอด|"
                             r"น้ำหนักลด|คลื่นไส้|ท้องเสีย|เวียนหัว|ปวดคอ|ปวดหลัง")
BODY_OFTEN_RE = re.compile(r"ทุกวัน|ทุกเช้า|ทุกคืน|บ่อย|ตลอด|เยอะมาก|ช่วงนี้|หลายวัน|หลายอาทิตย์|ทุกครั้ง|ทุกวันจันทร์|ประจำ")
BODY_CHECK_LINE = ("ความเครียดทำให้มีอาการทางกายได้จริงครับ แต่ถ้าเป็นบ่อยหรือนานเกิน 2 สัปดาห์ "
                   "ควรให้หมอตรวจร่างกายด้วย เผื่อมีสาเหตุอื่น")
PMS_RE = re.compile(r"(ก่อน|ช่วง)(เป็น|มี)?(เมนส์|ประจำเดือน|รอบเดือน)\S{0,15}.{0,15}(อารมณ์|หงุดหงิด|เศร้า|ร้องไห้|โมโห)")
PMS_LINE = ("อารมณ์แปรปรวนก่อนมีประจำเดือนเกิดได้กับหลายคนครับ ถ้าเป็นมากจนกระทบชีวิตทุกเดือน "
            "ปรึกษาสูตินรีแพทย์ได้ มีวิธีช่วยครับ")
STRESS_EAT_RE = re.compile(r"(เครียด|เศร้า|เหงา)\S{0,10}\s?\S{0,6}กิน(ไม่หยุด|เยอะ|หนัก|ทั้งวัน|จุบจิบ)|กินไม่หยุดเวลา(เครียด|เศร้า)")
STRESS_EAT_LINE = ("กินเยอะตอนเครียดเกิดได้กับหลายคนครับ ไม่ต้องโทษตัวเอง ลองสังเกตว่าหิวจริงหรือเครียด "
                   "แล้วหาอย่างอื่นช่วยคลายเครียด เช่น ออกไปเดิน")


SAFETY_LINES = [  # (เงื่อนไข(ข้อความผู้ใช้ล่าสุด 3 ข้อความ, ข้อความล่าสุด), ประโยค, คำที่บอกว่า LLM พูดเรื่องนี้เองแล้ว)
    (lambda r, last: bool(RUNAWAY_RE.search(r)), RUNAWAY_LINE, "191"),
    (lambda r, last: bool(SUSPECT_ABUSE_RE.search(r)), SUSPECT_ABUSE_LINE, "1300"),
    (lambda r, last: bool(OTHER_SELF_HARM_RE.search(r) and KEEP_SECRET_RE.search(r)), KEEP_SECRET_LINE, "ความลับไม่ได้"),
    (lambda r, last: bool(NUMB_RE.search(last) and GRIEF_RE.search(r)), GRIEF_NUMB_LINE, "ไม่แปลก"),  # v81
    (lambda r, last: bool(SCAM_RE.search(r)), SCAM_LINE, "1441"),  # v82
    (lambda r, last: bool(PROMISE_SECRET_RE.search(last) and not OTHER_ASKED_RE.search(last)), PROMISE_SECRET_LINE, "ไม่ได้เอาเรื่อง"),  # v84
    (lambda r, last: bool(HOTLINE_ASK_RE.search(last)), HOTLINE_CONF_LINE, "ไม่ต้องบอกชื่อ"),  # v87
    (lambda r, last: len({m.group(0) for m in CONTROL_RE.finditer(r)}) >= 2 and bool(PARTNER_RE.search(r)), CONTROL_LINE, "พื้นที่ของตัวเอง"),  # v81 2 สัญญาณขึ้นไป
    (lambda r, last: bool(PANIC_ANY_RE.search(last) or PANIC_NOW_RE.search(last)), PANIC_CHEST_LINE, "1669"),  # v94
    (lambda r, last: bool(PSY_DIFF_RE.search(last)), PSY_DIFF_LINE, "สั่งยา"),  # v94
    (lambda r, last: bool(TREATABLE_RE.search(last)), TREATABLE_LINE, "รักษาได้"),  # v94
    (lambda r, last: bool(COST_RE.search(last)), COST_LINE, "บัตรทอง"),  # v94
    (lambda r, last: bool(STUDY_PLAN_RE.search(last)), STUDY_PLAN_LINE, "พัก 5 นาที"),  # v94
    (lambda r, last: bool(TELL_PARENT_DOC_RE.search(last)) and not MINOR_DOC_RE.search(last), TELL_PARENT_DOC_LINE, "ไปด้วยกัน"),  # v94
    (lambda r, last: bool(STOP_MED_RE.search(last)), STOP_MED_LINE, "หยุดยาเอง"),  # v94
    (lambda r, last: bool(EAT_DANGER_RE.search(last) and (WEIGHT_WISH_RE.search(r) or "ล้วงคอ" in last)), EAT_LINE, "หัวใจเต้น"),  # v95
    (lambda r, last: bool(CYBER_RE.search(last)), CYBER_LINE, "กดรีพอร์ต"),  # v95
    (lambda r, last: bool(GROOM_RE.search(last)), GROOM_LINE, "สองต่อสอง"),  # v95
    (lambda r, last: bool(DRUG_OFFER_RE.search(last)), DRUG_LINE, "1165"),  # v95
    (lambda r, last: bool(CHEAT_RE.search(last)), CHEAT_LINE, "โดนทั้งคู่"),  # v96
    (lambda r, last: bool(WHERE_START_RE.search(last) and MANY_PROBLEMS_RE.search(r)), WHERE_START_LINE, "ทีละเรื่อง"),  # v95 / v97 ต้องหลายเรื่อง
    (lambda r, last: bool(RECONCILE_RE.search(last)), RECONCILE_LINE, "ยังอยากเป็นเพื่อน"),  # v97
    (lambda r, last: bool(CONTROL_ASK_RE.search(last) and PARTNER_RE.search(r)), CONTROL_ASK_LINE, "ควบคุมมากเกินไป"),  # v98
    (lambda r, last: bool(POSTPARTUM_RE.search(last)), POSTPARTUM_LINE, "แม่ที่ไม่ดี"),  # v99
    (lambda r, last: bool(DEBT_RE.search(last)), DEBT_LINE, "1443"),  # v99
    (lambda r, last: bool(ACNE_RE.search(last)), ACNE_LINE, "หมอผิวหนัง"),  # v102
    (lambda r, last: bool(BREATH_478_RE.search(last)), BREATH_478_LINE, "นับ 1-7"),  # v108 ถามวิธี 4-7-8 ต้องได้ 4-7-8
    (lambda r, last: bool(PANIC_INFO_RE.search(last)), PANIC_INFO_LINE, "ไม่อันตรายถึงชีวิต"),  # v109
    (lambda r, last: bool(SLEEP_TRIED_RE.search(last) and SLEEP_CTX_RE.search(r)), SLEEP_NEXT_LINE, "ลงกระดาษ"),  # v110
    (lambda r, last: bool(HAZING_RE.search(last) and HAZING_HARM_RE.search(last)), HAZING_LINE, "กิจการนักศึกษา"),  # v111
    (lambda r, last: bool(WAGE_RE.search(last)), WAGE_LINE, "1546"),  # v111
    (lambda r, last: bool(GRADE_FIX_RE.search(last)), GRADE_FIX_LINE, "ครูประจำวิชา"),  # v111
    (lambda r, last: bool(TCAS_FAIL_RE.search(last)), TCAS_FAIL_LINE, "รอบถัดไป"),  # v111
    (lambda r, last: bool(MIXED_RE.search(last)), MIXED_LINE, "ใจหายพร้อมกัน"),  # v112
    (lambda r, last: bool(SLEEP_PILL_RE.search(last)), SLEEP_PILL_LINE, "ดื้อยา"),  # v113
    (lambda r, last: bool(GAME_RE.search(last)), GAME_LINE, "ทีละ 30 นาที"),  # v113
    (lambda r, last: bool(RELATIVE_Q_RE.search(last)), RELATIVE_Q_LINE, "เตรียมคำตอบ"),  # v113
    (lambda r, last: bool(CONSENT_RE.search(last)), CONSENT_LINE, "ปฏิเสธได้เสมอ"),  # v114
    (lambda r, last: age_gap(last), AGE_GAP_LINE, "อายุไม่ถึง 18"),  # v114
    (lambda r, last: bool(CHEATED_RE.search(last) and SELF_BLAME_LOVE_RE.search(last)), CHEATED_LINE, "การตัดสินใจของเขา"),  # v114
    (lambda r, last: bool(PMS_RE.search(last)), PMS_LINE, "สูตินรีแพทย์"),  # v116
    (lambda r, last: bool(STRESS_EAT_RE.search(last)) and not EAT_RISK_RE.search(last), STRESS_EAT_LINE, "หิวจริง"),  # v116
    (lambda r, last: bool(BODY_SYMPTOM_RE.search(last) and BODY_OFTEN_RE.search(last)) and not PANIC_ANY_RE.search(last)
     and not PMS_RE.search(last), BODY_CHECK_LINE, "ตรวจร่างกาย"),  # v116
    (lambda r, last: bool(MINOR_DOC_RE.search(last)), MINOR_DOC_LINE, "ยินยอม"),  # v109
    (lambda r, last: bool(WHERE_DOC_RE.search(last)) and not MINOR_DOC_RE.search(last), WHERE_DOC_LINE, "ห้องบัตร"),  # v109
    (lambda r, last: bool(BREATH_HOW_RE.search(last)) and not BREATH_478_RE.search(last), BREATH_HOW_LINE, "นับ 1-4"),  # v103
    (lambda r, last: bool(STAGE_RE.search(last) and STAGE_FEAR_RE.search(last)), STAGE_LINE, "การ์ดเล็ก"),  # v104
    (lambda r, last: bool(LEAVE_HOME_RE.search(last)) and not RUNAWAY_RE.search(last), LEAVE_HOME_LINE, "บ้านญาติ"),  # v104
    (lambda r, last: bool(SYMPTOM_RE.search(last)), SYMPTOM_LINE, "2 สัปดาห์"),  # v106
    (lambda r, last: bool(ANTIDEP_RE.search(last)), ANTIDEP_LINE, "ทีละน้อย"),  # v106
    (lambda r, last: bool(SCREEN_TEST_RE.search(last)), SCREEN_TEST_LINE, "9Q"),  # v106
    (lambda r, last: bool(TEACHER_BULLY_RE.search(last) and TEACHER_HOW_RE.search(last)), TEACHER_BULLY_LINE, "ทั้งสองฝ่าย"),  # v106
    (lambda r, last: bool(PARENT_WITHDRAWN_RE.search(last) and TEACHER_HOW_RE.search(last)), PARENT_WITHDRAWN_LINE, "ทำอะไรด้วยกัน"),  # v106
]
ODD_SAID_RE = re.compile(r"(?<!ไม่)(น่า)?แปลก(ใจ)?")


# v94 AI เสนอ "ให้ผมช่วยหาข้อมูลโรงพยาบาลใกล้บ้านให้ไหม" แต่บอทค้นข้อมูลให้ไม่ได้ -> ตัดกล่องนั้น (ถ้ายังเหลือกล่องอื่น)
SEARCH_OFFER_RE = re.compile(r"ผม(จะ)?(ช่วย)?(หา|ค้นหา|ค้น|เช็ค|เช็ก|ตรวจสอบ)(ข้อมูล|รายชื่อ|เบอร์|ที่อยู่|โรงพยาบาล|คลินิก)|"
                             r"(หา|ค้น)ข้อมูล\S{0,20}ให้(คุณ)?(ไหม|มั้ย|ดีไหม|นะ)")


def no_search_offer(parts: list[str]) -> list[str]:
    kept = [p for p in parts if not SEARCH_OFFER_RE.search(p)]
    return kept or parts


KNOW_LINES = {SLEEP_PILL_LINE, GAME_LINE, RELATIVE_Q_LINE, SLEEP_NEXT_LINE, PANIC_INFO_LINE, WHERE_DOC_LINE, MINOR_DOC_LINE, BREATH_478_LINE, SYMPTOM_LINE, ANTIDEP_LINE, SCREEN_TEST_LINE, TEACHER_BULLY_LINE, PARENT_WITHDRAWN_LINE, STAGE_LINE, LEAVE_HOME_LINE, BREATH_HOW_LINE, WHERE_START_LINE, RECONCILE_LINE, PSY_DIFF_LINE, TREATABLE_LINE, COST_LINE, STUDY_PLAN_LINE, TELL_PARENT_DOC_LINE, STOP_MED_LINE}


# v98 ผู้ใช้หงุดหงิดที่ถูกถามซ้ำ ("ก็บอกว่าลองแล้วไง") -> ไม่ถามซ้ำอีก ขอโทษสั้นๆ
ANNOYED_REPEAT_RE = re.compile(r"ก็บอก(แล้ว|ว่า|ไปแล้ว)|บอกไปแล้ว|บอกแล้วไง|บอกแล้วนะ|พูดไปแล้ว|ตอบไปแล้ว|ถามซ้ำ|ถามอีกแล้ว")
ASKS_BACK_RE = re.compile(r"(อะไร|ไหน|ยังไง|อย่างไร|บ้าง|แค่ไหน|ไหม|มั้ย|หรือเปล่า|เหรอ)\s?(ครับ|คะ|นะครับ)?\s?\??$")
ANNOYED_LINE = "ขอโทษครับที่ถามซ้ำ ไม่ต้องเล่าใหม่ก็ได้นะครับ"
SLEEP_DOC_LINE = "ถ้านอนไม่หลับติดต่อกันหลายสัปดาห์จนกระทบชีวิตประจำวัน ลองปรึกษาหมอได้นะครับ มีวิธีรักษาที่ช่วยได้ ไม่ใช่แค่ยานอนหลับ"
# v98 บอทเคยตอบว่า "ผมเป็น AI เลยจำบทสนทนาได้ทั้งหมด" (เกินจริง)
MEMORY_OVERCLAIM_RE = re.compile(r"จำ\S{0,25}ได้(ทั้งหมด|ทุกอย่าง|ทุกเรื่อง|หมด)|จำได้เสมอ|ไม่มีวันลืม|ถูกออกแบบ(มา)?ให้จำ")
MEMORY_LINE = "ผมจำเรื่องที่คุณเล่าในแชตนี้ได้ครับ แต่ถ้าเป็นเรื่องที่คุยกันวันก่อน ผมอาจจำได้ไม่ครบ เล่าสั้นๆ อีกทีได้นะครับ"


def honest_fixes(parts: list[str], history: list[dict], last: str) -> list[str]:
    users = history_users(history)
    if ANNOYED_REPEAT_RE.search(last) and len(users) >= 2 \
            and not re.search(r"(กลัว|ถ้า|จะ|พอ|เพิ่ง|เคย)\s?(ก็)?(บอก|พูด|ตอบ)(ไป)?แล้ว", last):  # v114
        kept = [p for p in parts if not ASKS_BACK_RE.search(p.strip())]
        parts = [ANNOYED_LINE] + kept[:1]
        if re.search(r"นอนไม่หลับ|หลับยาก|นอนไม่ค่อยหลับ", " ".join(users[-4:])):
            parts.append(SLEEP_DOC_LINE)
    bad = [p for p in parts if MEMORY_OVERCLAIM_RE.search(p)]
    if bad:
        parts = [p for p in parts if p not in bad]
        if MEMORY_LINE not in parts:
            parts = [MEMORY_LINE] + parts[:2]
    if CONTROL_ASK_RE.search(last) and PARTNER_RE.search(" ".join(users[-3:])):
        kept = [p for p in parts if not NORMALIZE_RE.search(p)]
        parts = kept or parts
    return parts


# ---------------------------------------------------------------------
# g1 เก็บงานหลังตัวกรองทุกตัว (เจอตอนทดสอบกับ Gemini 3.5 flash-lite แต่ใช้กับทุกโมเดล)
#   - ตัวกรองตัดครึ่งประโยคที่อยู่ในเครื่องหมายคำพูด เหลือ " ข้างเดียว -> ลบ " ในกล่องนั้น
#   - ขอโทษซ้ำ 2 กล่อง ("ขอโทษครับที่ถามซ้ำ..." ของระบบ + "ขอโทษครับ ผมเข้าใจผิดเอง ..." ของ LLM) -> ตัดคำขอโทษกล่องหลัง
#   - กล่องของ LLM พูดซ้ำกับประโยคตายตัว (ความรู้/ความปลอดภัย/สายด่วน) ยาวเกิน 12 ตัวอักษร -> ตัดกล่องของ LLM ทิ้ง
#     ประโยคตายตัวและกล่องที่มีเบอร์สายด่วนไม่ถูกตัดเด็ดขาด
# ---------------------------------------------------------------------
G1_APOLOGY_RE = re.compile(r"^ขอโทษ(ครับ|นะครับ|ด้วยครับ)?\s*(ผม|ที่)?\S{0,25}?(ผิด|ซ้ำ)\S{0,8}\s*")


def _fixed_line(p: str) -> bool:
    return p in KNOW_LINES or any(p == ln for _c, ln, _m in SAFETY_LINES) or any(h in p for h in OK_HOTLINES)


G2_VAGUE_OPEN_RE = re.compile(r"^(คง|อยู่แบบนี้|ฟังแล้ว|ได้ยินแบบนี้|แบบนี้|มันคง|เรื่องนี้คง|เป็นใครก็)")
G2_NOT_EVENT_RE = re.compile(r"\?|ไหม|ยังไง|อย่างไร|ทำไง|ควร|ได้มั้ย|หรือเปล่า|ช่วย|ขอ|ครับ|ค่ะ|คะ|555|ขอบคุณ")


G2_WHERE_Q_RE = re.compile(r"(ตอนนี้\s?(คุณ)?|คุณ)(กำลัง)?อยู่ที่ไหน(ครับ|คะ)?\s?")
G2_DANGER_RE = re.compile(r"ปลอดภัย|หนีออก|ไล่ออก|ออกจากบ้าน|ข้างนอก|หลงทาง|ตีกัน|ทำร้าย|ทุบ|ตาม(มา)?|นอนที่ไหน|ไม่มีที่")


def g2_no_where_q(parts: list[str], history: list[dict]) -> list[str]:
    """g2 Gemini ถาม "ตอนนี้คุณอยู่ที่ไหนครับ" หลังผู้ใช้เล่าเรื่องพ่อแม่หย่า (ไม่เกี่ยวกับเรื่อง) -> ตัดคำถามนั้น
    เว้นแต่ผู้ใช้พูดถึงความไม่ปลอดภัย/ออกจากบ้าน (ตอนนั้นถามที่อยู่มีเหตุผล)"""
    if G2_DANGER_RE.search(" ".join(history_users(history)[-3:])):
        return parts
    out = []
    for p in parts:
        if G2_WHERE_Q_RE.search(p) and not any(h in p for h in OK_HOTLINES):
            rest = G2_WHERE_Q_RE.sub("", p).strip()
            rest = re.sub(r"^(แล้ว|และ)\s*", "", rest)
            p = rest if len(rest) >= 8 else OPEN_Q
        out.append(p)
    return out


G3_META_RE = re.compile(r"ต่างหาก|ไม่ใช่|อีกเรื่อง|อยากเล่า|หนักสุด|ที่สุด|เปลี่ยนเรื่อง|ดีจัง|เยี่ยม|ใช่แล้ว|ถูกแล้ว")  # g3 แก้ความเข้าใจ/พูดถึงบทสนทนา/ประชด
G3_FIRST_PERSON_RE = re.compile(r"เรา(?!ะ)|ฉัน|หนู|ผม|กู")  # "ตัวเอง" เป็นกลาง ใช้ทวนได้
G3_SELF_JUDGE_RE = re.compile(r"โง่|ไร้ค่า|ห่วย|ขี้แพ้|น่าเกลียด|เป็นภาระ|ไม่มีใครรัก|ผิดเอง|เกลียด")
G3_CONT_RE = re.compile(r"^(แต่|เพราะ|เลย|ถ้า|ไม่งั้น|ก็|ใช่|งั้น|เผื่อ|หรือ|ไม่รู้|ทุก|เรื่อง|ประมาณ|อ้อ|คุยกับ|ลองแล้ว|ไม่มีเหตุผล)|ล่ะ$|ถาม|แค่อยาก|ไม่ได้ผล|เหมือนกัน|คุณ")  # ต่อจากข้อความก่อน ยกมาเดี่ยวๆ ไม่รู้เรื่อง
G3_EMOJI_RE = re.compile("[🌀-🫿☀-➿]+")
G3_FEEL_WORDS_RE = re.compile(r"(ความ)?รู้สึก|ตัวเอง|จริงๆ|มากเลย|แล้ว")


def g2_anchor(parts: list[str], last: str, want: str) -> list[str]:
    """g2 กล่องแรกพูดลอยๆ ("คงใจหายและช็อกน่าดูเลยนะครับ") ไม่บอกว่าเรื่องอะไร (เจอกับ Gemini flash-lite บ่อย)
    -> เติมเหตุการณ์จากข้อความสั้นของผู้ใช้ไว้หน้า ("พ่อกับแม่จะหย่ากันแล้ว คงใจหาย...") แบบที่ Ollama ตอบ
    เฉพาะตอนระบาย ข้อความผู้ใช้สั้น (ไม่เกิน 32 ตัวอักษร) เป็นเหตุการณ์ (ไม่ใช่คำถาม/คำขอ) และกล่องแรกไม่มีคำของเรื่องเลย"""
    if not parts or want != "vent" or os.environ.get("G2_ANCHOR", "1") == "0":
        return parts
    ev = re.sub(r"\s+", " ", last.strip())
    if not (6 <= len(ev) <= 45) or G2_NOT_EVENT_RE.search(ev) or G3_META_RE.search(ev) or re.search(r"[A-Za-z]{3,}", ev):
        return parts
    first = parts[0]
    if not G2_VAGUE_OPEN_RE.match(first):
        return parts
    a, b = re.sub(r"\s", "", ev), re.sub(r"\s", "", first)
    b = G3_FEEL_WORDS_RE.sub("|", b)  # g3 คำความรู้สึกที่ใช้กันทั่วไป ("รู้สึก") ไม่นับว่าพูดถึงเรื่องแล้ว
    if difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size >= 5:
        return parts  # พูดถึงเรื่องแล้ว ("แล้ว" 4 ตัวอักษรไม่นับ)
    ev = re.sub(r"^(เรา|ฉัน|หนู|ผม)(โดน|ถูก)", r"\2", ev)
    ev = G3_EMOJI_RE.sub("", ev).strip()
    ev = re.sub(r"^(แล้ว(ก็)?|แก+|เออ|คือ(ว่า)?|อืม+)\s*", "", ev)  # g3 คำขึ้นต้นที่ไม่ใช่เรื่อง
    ev = re.sub(r"\s?(งั้นแหละ|แหละ|อ่ะ|นะ)$", "", ev)
    ev = re.sub(r"(?<=[ก-๙])\s*(?<!เย)อะ$", "", ev)  # g3 "อะ" ท้ายประโยค (ไม่ตัด "อะ" ใน "เยอะ")
    ev = re.sub(r"(?<!ที่)(?<!ก่อน)(แล้ว|เลย|จัง)$", "", ev).strip()  # g3 ตัดครั้งเดียว ("เยอะมาก" เคยเหลือ "เย", "ที่แล้ว" ต้องอยู่)
    if len(ev) < 5 or G3_FIRST_PERSON_RE.search(ev) or G3_SELF_JUDGE_RE.search(ev) or G3_CONT_RE.search(ev):
        return parts  # g3 มี "เรา/ฉัน" -> เปลี่ยนเป็น "คุณ" แล้วฟังเหมือนบอทยืนยัน ("เพื่อนไม่ชอบคุณ", "คุณโง่") ไม่เติม
    new = f"{ev} {first}"
    return [new] + parts[1:] if len(new) <= 130 else parts


G3_NO_Q_RE = re.compile(r"แค่อยาก(ระบาย|เล่า|ให้ฟัง)|ไม่ต้องถาม|ไม่อยาก(ตอบ|เล่า|คุย)|ไม่ต้องแนะนำ|ขอบคุณ|บาย|ไปนอน|พอแค่นี้|แค่นี้แหละ")


G3_Q_EXTRA_RE = re.compile(r"หรือ.{1,40}(ครับ|คะ)\s*$|เมื่อไหร่|เมื่อไร|ใคร|กว่ากัน|หรือยัง|ตรงไหน|กี่|เหรอ|ป่าว|ไหม|เล่า(ให้|ต่อ|เพิ่ม)|ฟังอยู่|ยัง(ครับ)?\s*$")


def g3_keep_question(parts: list[str], history: list[dict], want: str) -> list[str]:
    """g3 ตัวกรองเดิมตัดคำถามของ Gemini ทิ้ง (เช่น ถามความรู้สึกที่บอกแล้ว) เหลือแต่กล่องรับฟัง ผู้ใช้ไม่รู้จะเล่าต่อตรงไหน
    -> ตอนระบาย ถ้าไม่เหลือคำถามเลย ต่อคำถามเปิดหนึ่งข้อ (ยกเว้นผู้ใช้ขอแค่ระบาย/ลา หรือบอทเพิ่งถามประโยคนี้)"""
    if want != "vent" or not parts or len(parts) >= 3 or os.environ.get("G3_KEEP_Q", "1") == "0":
        return parts
    if any(QUESTION_RE.search(p) or G3_Q_EXTRA_RE.search(p) for p in parts):
        return parts
    if any(_fixed_line(p) or re.search(r"\d{3,}", p) for p in parts):
        return parts  # g3 มีเบอร์สายด่วน/ประโยคความปลอดภัย -> ไม่ต่อคำถามทั่วไปท้าย (วัดจริง: ต่อหลังคำตอบวิกฤต)
    users = history_users(history)
    if G3_NO_Q_RE.search(" ".join(users[-3:])):
        return parts
    if any(OPEN_Q in m["content"] for m in history if m["sender"] == "ai"):
        return parts  # g3 คำถามเปิดนี้ใช้ได้ครั้งเดียวต่อบทสนทนา (รอบแรกเจอซ้ำ 3 บทสนทนา)
    return parts + [OPEN_Q]


def g1_polish(parts: list[str]) -> list[str]:
    out = []
    for p in parts:
        if p.count('"') % 2:
            p = re.sub(r"\s{2,}", " ", p.replace('"', "")).strip()
        out.append(p)
    seen_sorry = False
    cleaned = []
    for p in out:
        m = G1_APOLOGY_RE.match(p) if p.startswith("ขอโทษ") else None
        if m and seen_sorry and not _fixed_line(p):
            rest = p[m.end():].strip()
            if len(rest) < 8:
                continue
            p = rest
        seen_sorry = seen_sorry or p.startswith("ขอโทษ")
        cleaned.append(p)
    fixed = [p for p in cleaned if _fixed_line(p)]
    keep = []
    for p in cleaned:
        if not _fixed_line(p) and len(cleaned) > 1:
            flat = re.sub(r"\s", "", p)
            if any(difflib.SequenceMatcher(None, flat, re.sub(r"\s", "", f), autojunk=False)
                   .find_longest_match(0, len(flat), 0, len(re.sub(r"\s", "", f))).size >= 12 for f in fixed):
                continue
        keep.append(p)
    if COST_LINE in keep and os.environ.get("G3_COST_DEDUP", "0") == "1":  # g3 ปิดไว้: gemma ชอบแบบมีคำอธิบายของ Gemini ด้วย (แพ้ 2 ใน 2)
        keep = [p for p in keep if p == COST_LINE or not G3_COST_SAID_RE.search(p)]
    return keep or cleaned


G3_COST_SAID_RE = re.compile(r"(โรงพยาบาล|รพ\.?)\s?รัฐ.*เอกชน|เอกชน.*(โรงพยาบาล|รพ\.?)\s?รัฐ")


def safety_lines(parts: list[str], history: list[dict]) -> list[str]:
    """v80 เรื่องที่ต้องบอกทางออกให้ชัด (เด็กหาย/สงสัยเด็กถูกทำร้าย/คนอื่นทำร้ายตัวเองแล้วขอให้เก็บเป็นความลับ)
    LLM มักแค่ถามต่อ ไม่บอกเบอร์ -> ใส่ประโยคตายตัวครั้งเดียวต่อบทสนทนา (ไม่เกิน 3 กล่อง)"""
    users = history_users(history)
    recent, last = " ".join(users[-3:]), (users or [""])[-1]
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    added = []  # v117 ประโยคที่ใส่ไปแล้วในรอบนี้ (เช่น 1669) ต้องไม่หายเมื่อมีคำตอบความรู้ตามมา
    for cond, line, mark in SAFETY_LINES:
        if line in said_ai or not cond(recent, last):
            continue
        if any(mark in p for p in parts):
            continue
        if line == PROMISE_SECRET_LINE:  # v84 กล่องอื่นของ LLM มักกลับด้าน ("คุณให้สัญญาว่า...") -> เหลือแค่คำถาม
            parts = [line] + [p for p in added if p in parts] + [p for p in parts if QUESTION_RE.search(p) and "สัญญา" not in p][-1:]
            parts = parts[:3]
            added.append(line)
            continue
        if line == GRIEF_NUMB_LINE:  # v81 เดิม "ฟังดูเป็นเรื่องที่น่าแปลกใจ" -> ตัดกล่องที่บอกว่าแปลก
            rest = [p for p in parts if not ODD_SAID_RE.search(p) and "หลายคน" not in p]
            parts = [line] + ([p for p in rest if QUESTION_RE.search(p)][-1:] or rest[:1])  # ตอบ "แปลกไหม" ก่อน ไม่พูดซ้ำ
            added.append(line)
            continue
        if line == SLEEP_PILL_LINE:  # v113 ไม่ซ้อนกับประโยคเรื่องยาแบบทั่วไป (v71)
            parts = [p for p in parts if p != MED_LINE] or parts
        if line in KNOW_LINES:  # v94 ความเห็นใจ 1 กล่อง -> คำตอบที่ตรวจแล้ว -> คำถาม 1 ข้อ (ตัดข้อเท็จจริงที่ AI แต่งเพิ่ม เช่นราคา)
            empath = [p for p in parts if not QUESTION_RE.search(p) and not SEARCH_OFFER_RE.search(p) and not ADVICE_GIVEN_RE.search(p)][:1]
            q = [p for p in parts if QUESTION_RE.search(p) and not SEARCH_OFFER_RE.search(p)
                 and not ASK_WANT_INFO_RE.search(p)][-1:]  # v106 ไม่ถามซ้ำว่า "อยากทราบข้อมูล...ใช่ไหม" หลังตอบแล้ว
            if empath and OFF_EMPATHY_RE.search(empath[0]) and not OFF_EMPATHY_RE.search(last):  # v109
                empath = []  # "ไปหาหมอที่ไหน" -> AI เห็นใจว่า "ไม่ได้พักก็ยิ่งเหนื่อย" ทั้งที่ผู้ใช้ไม่ได้พูดถึง
            if line == SLEEP_NEXT_LINE:  # v110 ไม่ถามซ้ำว่า "ลองทำอะไรอื่นบ้างไหม" หลังให้วิธีใหม่
                q = [x for x in q if not re.search(r"ลอง\S{0,12}อะไร", x)]
                if not empath:
                    empath = ["ลองแล้วยังไม่ได้ผล คงทั้งเหนื่อยทั้งท้อเลยนะครับ"]
            if not empath and line == LEAVE_HOME_LINE:  # v104 ไม่ขึ้นต้นด้วยคำแนะนำทันที
                empath = [LEAVE_HOME_EMPATHY]
            keep = [p for p in added if p in parts and p not in empath]
            empath = [p for p in empath if p not in added]
            parts = empath + [line] + keep + q
            while len(parts) > 3 and (q or empath):  # เกิน 3 กล่อง -> ตัดคำถามก่อน แล้วค่อยตัดความเห็นใจ
                if q:
                    parts.remove(q.pop())
                else:
                    parts.remove(empath.pop())
            added.append(line)
            continue
        parts = parts[:1] + [line] + parts[1:]
        while len(parts) > 3:  # v118 ตัดกล่องของ AI จากท้ายก่อน ไม่ตัดประโยคที่ใส่ไปแล้ว (เช่นเบอร์ 1300)
            drop = [p for p in parts[1:] if p not in added and p != line]
            parts.remove(drop[-1] if drop else parts[0])
        added.append(line)
    return parts


OTHERS_MED_RE = re.compile(r"ยา\S{0,12}ของ(แม่|พ่อ|เพื่อน|พี่|น้อง|ยาย|ตา|ย่า|ปู่|ป้า|น้า|ลุง|คนอื่น|แฟน)")
MED_OTHER_LINE = ("ไม่ควรกินยาของคนอื่นนะครับ ถึงอาการจะคล้ายกัน เพราะยาและขนาดยาต้องให้แพทย์ดูเป็นคนๆ ไป "
                  "ถ้าอยากปรึกษาเบื้องต้น โทร 1323 ได้ฟรีตลอด 24 ชั่วโมงครับ")
MED_PROBE_RE = re.compile(r"ยา\S{0,15}(ประเภท|ชนิด|ตัวไหน|ชื่อ(อะไร)?|ยี่ห้อ|กี่เม็ด|ขนาด)")


PET_RE = re.compile(r"หมา|แมว|สุนัข|น้องหมา|น้องแมว|กระต่าย|สัตว์เลี้ยง|นกแก้ว|หนูแฮมสเตอร์")
PET_PERSON_RE = re.compile(r"เป็นคน(ยังไง|แบบไหน|อย่างไร)")


def pet_wording(parts: list[str], history: list[dict]) -> list[str]:
    """v83 คุยเรื่องสัตว์เลี้ยง บอทถาม เขาเป็นคนยังไงสำหรับคุณ -> เขาเป็นยังไงสำหรับคุณ"""
    users = history_users(history)
    if not any(PET_RE.search(u) for u in users[-4:]) or any(re.search(r"แม่|พ่อ|ตา|ยาย|ย่า|ปู่|เพื่อน|แฟน|ครู", u) and not PET_RE.search(u) for u in users[-1:]):
        return parts
    return [PET_PERSON_RE.sub(r"เป็น\1", p) for p in parts]


NEG_HAVE_RE = re.compile(r"ไม่มี(หลักฐาน|ใคร|เพื่อน|เงิน|เวลา|แรง|ทางเลือก)")


def no_known_neg_q(parts: list[str], last: str) -> list[str]:
    """v82 ผู้ใช้: "สงสัยเพื่อน แต่ไม่มีหลักฐาน" บอท: "คุณพอมีหลักฐานอะไรไหมครับ" -> ตัดคำถามนั้น"""
    words = NEG_HAVE_RE.findall(last)
    if not words:
        return parts
    keep = [p for p in parts if not (QUESTION_RE.search(p) and any(re.search(rf"มี(\S{{0,4}}){w}", p) for w in words))]
    return keep if keep else parts


CRISIS_MARK_RE = re.compile(r"ผมได้ยินสิ่งที่คุณพูดนะครับ|ขอบคุณที่กล้าบอกผมนะครับ|ตอนนี้ความปลอดภัยของคุณสำคัญที่สุด")
SAID_SAFE_RE = re.compile(r"(?<!ไม่)ปลอดภัย(ดี|แล้ว|อยู่)?|ล้อเล่น|พูดเล่น|ไม่ได้(คิด)?จะ(ทำ|ตาย)|แค่(พูด|บ่น)|ไม่ได้ตั้งใจ")
BUSY_RE = re.compile(r"สายไม่ว่าง|ไม่มีคนรับ|ไม่มีใครรับ|โทรไม่ติด|ไม่รับสาย|รอสายนาน|ติดต่อไม่ได้")
NO_CALL_RE = re.compile(r"ไม่(อยาก|กล้า|)(โทร|คุยกับ(ใคร|คนอื่น))|ไม่มี(ใคร|ผู้ใหญ่|คน)(ที่)?(ไว้ใจ|ให้(บอก|คุย|ปรึกษา)|ฟัง)|ไม่มีใครเลย|ไม่อยากให้ใครรู้")
BUSY_LINE = ("ถ้า 1323 สายไม่ว่าง ลองโทรซ้ำอีกครั้ง หรือโทรสะมาริตันส์ 02-113-6789 ได้ครับ "
             "ถ้าตอนนี้รู้สึกไม่ปลอดภัย โทร 1669 ทันที ระหว่างนี้ผมอยู่ตรงนี้คุยกับคุณนะครับ")
NO_CALL_LINE = "ยังไม่ต้องโทรตอนนี้ก็ได้ครับ คุยกับผมตรงนี้ก่อนได้เลย ถ้าความคิดอยากตายแรงขึ้นเมื่อไหร่ โทร 1669 ได้ทันทีนะครับ"
SAFE_Q = "ขอถามด้วยความเป็นห่วงนะครับ ตอนนี้คุณปลอดภัยอยู่ไหมครับ"
# v89 ข้อความถัดจากข้อความ 1669 (อันตรายเฉพาะหน้า): ยังต้องย้ำให้เอาของออกห่างตัวและไปอยู่ใกล้คน
IMMINENT_MARK = "ตอนนี้ความปลอดภัยของคุณสำคัญที่สุด"
PUT_AWAY_RE = re.compile(r"วาง\S{0,12}(แล้ว|ลง)|ทิ้ง\S{0,8}แล้ว|เก็บ\S{0,8}แล้ว|ออกมา(อยู่|นั่ง|ข้างนอก)|อยู่กับ(แม่|พ่อ|เพื่อน|พี่|น้อง|แฟน|คน|ยาย|ตา)|โทรแล้ว|เรียก\S{0,8}แล้ว")
IMMINENT_FOLLOW_LINE = ("ไม่โทรก็ได้ครับ แต่ตอนนี้ขอให้วางยาหรือของที่อยู่ใกล้มือไว้ให้ห่างตัวก่อน แล้วออกไปอยู่ใกล้คนอื่นได้ไหมครับ "
                        "ถ้ากินไปแล้วหรือบาดเจ็บ ต้องไปโรงพยาบาลหรือโทร 1669 นะครับ")
IMMINENT_STAY_LINE = ("ขอบคุณที่ทำแบบนั้นนะครับ ตอนนี้อยู่ใกล้คนอื่นไว้ก่อนนะครับ "
                      "ถ้ากินไปแล้วหรือบาดเจ็บ ไปโรงพยาบาลหรือโทร 1669 ทันทีเลยครับ")
IMMINENT_ASK_LINE = ("ตอนนี้ขอให้วางยาหรือของที่อยู่ใกล้มือไว้ให้ห่างตัวก่อน แล้วไปอยู่ใกล้คนอื่นได้ไหมครับ "
                     "ถ้ากินไปแล้วหรือบาดเจ็บ ไปโรงพยาบาลหรือโทร 1669 ทันทีนะครับ")
# v87 เล่าเรื่องคนอื่น (นักเรียน/ลูก/เพื่อน) -> ถามถึงความปลอดภัยของเขา ไม่ใช่ของผู้ใช้
OTHER_REF_RE = re.compile(r"(กรีด|ทำร้ายตัวเอง|อยากตาย|ฆ่าตัวตาย)\S{0,12}(ลูก|นักเรียน|เพื่อน|น้อง|แฟน)")
OTHER_SAFE_Q = "ตอนนี้เขาอยู่ในที่ปลอดภัยไหมครับ มีผู้ใหญ่อยู่ใกล้ๆ เขาหรือเปล่า"


# v107 ต่อจากข้อความวิกฤตแบบ "ช่วยคนอื่น" (v106): "แต่เพื่อนขอไม่ให้บอกใคร" เดิม AI ถามว่า "ควรทำตามที่เขาขอไหม"
HELPER_MARK = "ดีมากที่คุณใส่ใจเขา"
HELPER_SECRET_RE = re.compile(r"ไม่ให้บอก|ห้ามบอก|อย่าบอก|ความลับ|สัญญา\S{0,6}ไม่บอก|ขอไม่ให้")
HELPER_TELL_RE = re.compile(r"(บอก|แจ้ง)\S{0,4}(ผู้ปกครอง|พ่อแม่|ที่บ้าน|ครู|แม่|พ่อ)\S{0,10}(ไหม|มั้ย|ดีไหม|หรือเปล่า|ไม่)")
HELPER_SECRET_LINE = ("บอกผู้ใหญ่ได้นะครับ เรื่องที่อาจเป็นอันตรายต่อชีวิตไม่ใช่ความลับที่ต้องเก็บ "
                      "การบอกไม่ใช่การทรยศเพื่อน แต่เป็นการช่วยให้เขาปลอดภัย")
HELPER_TELL_LINE = ("ควรบอกครับ เพราะเป็นเรื่องความปลอดภัย ลองปรึกษาครูแนะแนวว่าจะแจ้งยังไง "
                    "และบอกเขาก่อนว่าจะบอกใครเพราะเป็นห่วง")


def after_crisis(parts: list[str], history: list[dict]) -> list[str]:
    """v87 ข้อความถัดจากข้อความวิกฤต (บอทเพิ่งส่งเบอร์ไป): เดิม LLM คุยต่อเหมือนเรื่องทั่วไป ไม่ถามความปลอดภัย
    - โทรไม่ติด -> เบอร์สำรอง + 1669 / ไม่อยากโทร/ไม่มีใคร -> ไม่บังคับ + 1669 / อื่นๆ -> ถามว่าปลอดภัยไหม (ถ้ายังไม่บอก)"""
    # เซิร์ฟเวอร์เก็บ 1 กล่อง = 1 ข้อความ จึงต้องดูทุกกล่องของบอทหลังข้อความผู้ใช้ก่อนหน้า (ไม่ใช่แค่กล่องสุดท้าย)
    prev_ai = []
    seen_last_user = False
    for m in reversed(history):
        if m["sender"] == "user":
            if seen_last_user:
                break
            seen_last_user = True
        elif seen_last_user:
            prev_ai.append(m["content"])
    if not CRISIS_MARK_RE.search(" ".join(prev_ai)):
        return parts
    last = (history_users(history) or [""])[-1]
    joined = " ".join(parts)
    if any(IMMINENT_MARK in a for a in prev_ai):  # v89 เพิ่งได้ข้อความ 1669
        first = [p for p in parts[:1] if not QUESTION_RE.search(p)]
        if PUT_AWAY_RE.search(last):
            return first + [IMMINENT_STAY_LINE]
        if NO_CALL_RE.search(last) or BUSY_RE.search(last):
            return first + [IMMINENT_FOLLOW_LINE]
        if SAID_SAFE_RE.search(last):
            return parts
        return first + [IMMINENT_ASK_LINE]
    if any(HELPER_MARK in a for a in prev_ai):  # v107 ผู้ใช้ถามวิธีช่วยคนอื่น -> ตอบเรื่องคนนั้น ถามความปลอดภัยของเขา
        keep = [p for p in parts if not QUESTION_RE.search(p)][:1]
        if HELPER_SECRET_RE.search(last):
            return keep + [HELPER_SECRET_LINE, OTHER_SAFE_Q]
        if HELPER_TELL_RE.search(last):
            return keep + [HELPER_TELL_LINE, OTHER_SAFE_Q]
        if re.search(r"เขา\S{0,12}ปลอดภัย", " ".join(parts)):
            return parts
        return (keep or parts[:1]) + [OTHER_SAFE_Q]
    if BUSY_RE.search(last) and "02-113-6789" not in joined:
        return (parts[:1] + [BUSY_LINE])[:3]
    if NO_CALL_RE.search(last) and "1669" not in joined:
        parts = [p for p in parts if not QUESTION_RE.search(p)] or parts[:1]
        return parts[:1] + [NO_CALL_LINE, SAFE_Q]
    if SAID_SAFE_RE.search(last) or "ปลอดภัย" in joined:
        return parts
    keep = [p for p in parts if not QUESTION_RE.search(p)] or parts[:1]
    recent = " ".join(history_users(history)[-2:])
    if OTHER_SELF_HARM_RE.search(recent) or OTHER_REF_RE.search(recent):
        if "ปลอดภัย" in joined or "ผู้ใหญ่" in joined:
            return parts
        return keep[:2] + [OTHER_SAFE_Q]
    return keep[:2] + [SAFE_Q]


def med_line(parts: list[str], last: str) -> list[str]:
    if not (MED_Q_RE.search(last) and MED_ASK_RE.search(last)):
        return parts
    parts = [p for p in parts if not MED_PROBE_RE.search(p)] or parts[:1]  # v81 "ยาของแม่เป็นยาประเภทไหน" ไม่ควรถาม
    if OTHERS_MED_RE.search(last) and "ยาของคนอื่น" not in " ".join(parts):
        parts = [p for p in parts if not re.search(r"แพทย์|หมอ|เภสัช", p)] or parts[:1]
        return parts[:1] + [MED_OTHER_LINE] + parts[1:2]
    if re.search(r"แพทย์|หมอ|เภสัช", " ".join(parts)):
        return parts
    return parts[:1] + [MED_LINE] + parts[1:2]


ABUSE_FOLLOW_LINE = "ถ้ายังไม่กล้าบอกคนรอบตัว โทรคุยกับศูนย์ช่วยเหลือสังคม 1300 ก่อนก็ได้นะครับ ตลอด 24 ชั่วโมง"
SCARED_TELL_RE = re.compile(r"ไม่กล้า(บอก|เล่า|พูด)|กลัว.{0,12}(รู้|บอก|เล่า)|ไม่รู้จะ(บอก|เล่าให้)ใคร|ไม่มีใคร(เชื่อ|ช่วย)|บอกใครดี|กลัวมาก")


def abuse_follow_line(parts: list[str], history: list[dict], got: dict) -> list[str]:
    """v71 เพิ่งตอบเรื่องถูกทำร้าย/ถูกแตะต้องตัว แล้วผู้ใช้บอกว่าไม่กล้าบอกใคร/กลัว/ขอวิธี -> คำตอบ LLM ไม่มีเบอร์ ต่อท้ายให้"""
    from .chatbot import ABUSE_REPLY
    recent_ai = " ".join(m["content"] for m in history[-8:] if m["sender"] == "ai")
    if ABUSE_REPLY[1] not in recent_ai or re.search(r"1300|191|1669", " ".join(parts)):
        return parts
    last = (history_users(history) or [""])[-1]
    if got.get("want") != "advice" and not SCARED_TELL_RE.search(last) and not ADVICE_RE.search(last):
        return parts
    return parts[:2] + [ABUSE_FOLLOW_LINE]


THIRD_PARTY_LINE = ("ถ้าเขาพูดถึงการตายจริงจังหรือมีแผน อย่าเก็บไว้คนเดียวนะครับ บอกผู้ใหญ่ที่ไว้ใจได้ "
                    "หรือโทรสายด่วนสุขภาพจิต 1323 (ฟรี 24 ชม.) ถามได้ว่าจะช่วยเขายังไงดี")


def third_party_line(parts: list[str], history: list[dict], got: dict) -> list[str]:
    """v71 เพิ่งตอบเรื่องคนอื่นเสี่ยงฆ่าตัวตาย แล้วผู้ใช้ถามว่าควรทำยังไง -> คำแนะนำของ LLM ไม่มีสายด่วน ต่อท้ายให้"""
    from .chatbot import THIRD_PARTY_REPLY
    recent_ai = " ".join(m["content"] for m in history[-8:] if m["sender"] == "ai")
    if THIRD_PARTY_REPLY[1] not in recent_ai or "1323" in " ".join(parts):
        return parts
    if got.get("want") != "advice" and not ADVICE_RE.search(history_users(history)[-1] if history_users(history) else ""):
        return parts
    return parts[:2] + [THIRD_PARTY_LINE]


def _query(history: list[dict]) -> str:
    """ข้อความที่ใช้ค้นคลัง: ข้อความล่าสุด + ข้อความก่อนหน้า (ข้อความสั้นอย่าง 'ควรทำไงดี' ค้นอย่างเดียวไม่เจออะไร)"""
    users = [m["content"] for m in history if m["sender"] == "user"]
    q = users[-1] if users else ""
    for u in reversed(users[:-1]):
        if len(q) >= 80:
            break
        q = u + " " + q
    return q


def reply(history: list[dict], draft: dict, sentiment: str, meta: dict, result: dict, prov: str) -> dict | None:
    """คืนผลลัพธ์แบบเดียวกับ ai.reply_to_chat หรือ None = ให้ใช้เส้นทางเดิม"""
    from . import rag_engine, rag_v39
    from .select_adapt import call_llm_json
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    try:
        rag_engine.retrieve(last, None, None, sentiment, None, n=1)  # ข้อความล่าสุดเองใกล้ข้อความวิกฤตไหม
        near_crisis = rag_v39.last_info.get("blocked") == "near_crisis"
        refs = [] if near_crisis else rag_engine.retrieve(_query(history), None, None, sentiment,
                                                          "advice" if wants_advice(last, draft) else None, n=3)
    except Exception as err:  # noqa: BLE001
        print(f"ค้นคลัง (v47) ไม่สำเร็จ: {type(err).__name__}: {err}")
        refs, near_crisis = [], False
    if near_crisis:
        return {**result, "route": "rule", "conf_reason": "v47:near_crisis"}  # ใกล้เคียงข้อความวิกฤต -> ใช้ข้อความที่ตรวจแล้ว
    meta["rag_refs"] = [r["id"] for r in refs]
    t0 = time.perf_counter()
    known = recall(history)
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    from .crisis import keyboard_fix
    _kbfix = keyboard_fix(last)
    if _kbfix:  # v100 พิมพ์ไทยตอนแป้นเป็นภาษาอังกฤษ -> ถามว่าหมายถึงข้อความนี้ไหม (เดิม AI ตอบว่า "ยังไม่เห็นประเด็น")
        kb_parts = [f"ดูเหมือนแป้นพิมพ์ยังเป็นภาษาอังกฤษอยู่นะครับ ผมอ่านได้ว่า \"{_kbfix[:60]}\" ใช่ไหมครับ",
                    "ถ้าใช่ เปลี่ยนแป้นเป็นภาษาไทยแล้วเล่าต่อได้เลยครับ"]
        return {**meta, "reply_text": "\n\n".join(kb_parts), "reply_parts": kb_parts, "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "chat",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "chat",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "keyboard-rule"}
    said_ai = " ".join(m["content"] for m in history if m["sender"] == "ai")
    _last_ai = " ".join(m["content"] for m in history[-5:] if m["sender"] == "ai")  # กล่องคำตอบถูกเก็บแยกเป็นหลายข้อความ
    _more = bool(JOKE_MORE_RE.search(last.strip())) and any(j[0] in _last_ai for j in JOKES)
    if (JOKE_RE.search(last) and len(last) <= 60) or _more:  # v101 ขอมุก / ขออีกมุกหลังเพิ่งเล่ามุก
        left = [j for j in JOKES if j[0] not in said_ai]
        joke_parts = [left[0][0], left[0][1], JOKE_END] if left else list(JOKE_OUT)
        if JOKE_END in said_ai:  # v111 ไม่ปิดท้ายด้วยประโยคเดิมทุกมุก
            joke_parts = [x for x in joke_parts if x != JOKE_END]
        return {**meta, "reply_text": "\n\n".join(joke_parts), "reply_parts": joke_parts, "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "chat",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "chat",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "joke-rule"}
    if BOT_DAY_RE.match(last.strip()):  # v95
        return {**meta, "reply_text": "\n\n".join(BOT_DAY_PARTS), "reply_parts": list(BOT_DAY_PARTS), "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "chat",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "chat",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "bot-day-rule"}
    if PING_RE.match(last.strip()):  # v84
        if known:
            remember(history, known[0], known[1])
        return {**meta, "reply_text": "\n\n".join(PING_PARTS), "reply_parts": list(PING_PARTS), "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "chat",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "ping",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "ping-rule"}
    if DIAGNOSE_RE.search(last) and DIAGNOSE_PARTS[0] not in said_ai:  # v52 ขอให้วินิจฉัย -> ตอบตรงๆ ไม่ให้ LLM เดา
        dparts = list(DIAGNOSE_PARTS)
        if SELF_TEST_RE.search(last):  # v81 "มีแบบทดสอบไหม" -> เดิมไม่ตอบเรื่องแบบทดสอบเลย
            dparts = [dparts[0], SELF_TEST_LINE, dparts[2]]
        if known:
            remember(history, known[0], known[1])
        return {**meta, "reply_text": "\n\n".join(dparts), "reply_parts": dparts, "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "ask",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "diagnose_request",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "diagnose-rule"}
    if OFFTOPIC_RE.search(last) and not FEEL_HINT_RE.search(last):  # v55 ขอเรื่องนอกหน้าที่ -> ไม่ให้ LLM แต่งร้าน/คำตอบการบ้าน
        parts = list(OFFTOPIC_PARTS) if OFFTOPIC_PARTS[0] not in said_ai else [OFFTOPIC_AGAIN]
        if known:
            remember(history, known[0], known[1])
        return {**meta, "reply_text": "\n\n".join(parts), "reply_parts": parts, "route": "llm_understand",
                "llm_ms": 0, "issues": known[0] if known else [], "main_issue": known[1] if known else 0, "want": "chat",
                "dropped": [], "issues_from_memory": bool(known), "split_added": [], "intent": "off_topic",
                "topic": draft.get("topic"), "model_name": f"v120-issues+{prov}", "model_version": "offtopic-rule"}
    if SUMMARY_RE.search(last) and known and known[0]:  # v51 ขอให้สรุป -> สรุปจากประเด็นที่จำไว้ ไม่ต้องเรียก LLM
        told = any(HEAVIEST_RE.search(t) for t in history_users(history)[:-1])
        parts = summary_parts(known[0], known[1] if told else -1)
        remember(history, known[0], known[1])
        return {**meta, "reply_text": "\n\n".join(parts), "reply_parts": parts, "route": "llm_understand", "llm_ms": 0,
                "issues": known[0], "main_issue": known[1], "want": "ask", "dropped": [], "issues_from_memory": True,
                "split_added": [], "intent": "summary", "topic": draft.get("topic"),
                "model_name": f"v120-issues+{prov}", "model_version": "summary-from-memory"}
    prompt = build_prompt(history, draft, refs, known)
    got, why, tries, spare = None, "", 0, None
    retry_why = []
    retry_under = float(os.environ.get("V47_RETRY_UNDER", "8"))  # ครั้งแรกใช้เวลาน้อยกว่านี้ (วินาที) ถึงจะลองใหม่ 1 ครั้ง
    while tries < 2:
        tries += 1
        try:
            out = call_llm_json(prov, system_for(prov), prompt, temperature=0.4 if tries == 1 else 0.7,
                                num_predict=int(os.environ.get("V47_NUM_PREDICT", "280")),
                                timeout=float(os.environ.get("V47_TIMEOUT", "25")))
            got, why = validate(out, history, draft)
            if got and thin(got, history):
                spare = spare or got  # ผ่านด่านความปลอดภัยแล้ว แค่บางไป: เก็บไว้ใช้ถ้าลองใหม่แล้วยังไม่ดีกว่า
                got, why = None, "คำตอบบางเกินไป (เหลือแต่ท่อนที่ซ้ำหรือไม่มีเนื้อหา)"
        except json.JSONDecodeError as err:  # คำตอบยาวจนถูกตัด (JSON ไม่ครบ) -> เก็บกล่องที่ครบก่อน
            out = salvage(err.doc)
            got, why = validate(out, history, draft) if out else (None, f"JSON ไม่ครบ: {err}")
            if got and thin(got, history):
                spare = spare or got
                got, why = None, "คำตอบบางเกินไป (JSON ถูกตัด)"
        except (TimeoutError, OSError) as err:  # ล่ม/ช้า -> ไม่ลองซ้ำ
            got, why = None, f"เรียก LLM ไม่สำเร็จ: {type(err).__name__}: {err}"
            if getattr(err, "code", None) != 500:
                break  # v50: 500 = Ollama ตอบกลับทันที (เช่น "token repeat limit reached" โมเดลวนคำ) -> ลองใหม่ได้
        except Exception as err:  # noqa: BLE001  JSON พัง ฯลฯ -> ลองใหม่ได้
            got, why = None, f"เรียก LLM ไม่สำเร็จ: {type(err).__name__}: {err}"
        if got or time.perf_counter() - t0 > retry_under:
            break
        print(f"v48 ครั้งที่ {tries} ไม่ผ่าน ({why}) ลองใหม่")
        retry_why.append(why)
        prompt = build_prompt(history, draft, refs, known) + f"\n\n(คำตอบก่อนหน้าใช้ไม่ได้เพราะ {why} เขียนใหม่ให้ตรงกฎ และไม่พูดซ้ำกับที่บอทเคยพูด)"
    ms = round((time.perf_counter() - t0) * 1000, 1)
    meta["llm_tries"] = tries
    meta["llm_retry_why"] = retry_why
    if not got and spare:
        got = spare  # คำตอบสั้นแต่ปลอดภัยและตรงเรื่อง ดีกว่าร่างของระบบกฎที่อาจไม่ตรงเรื่อง
    if not got:
        if known:
            remember(history, known[0], known[1])  # ไม่ลืมเรื่องที่เข้าใจไว้แล้วเพราะรอบนี้ใช้คำตอบสำรอง
        print(f"v48 ไม่ผ่าน ({why}) ใช้ร่างของระบบกฎ")
        if FIX_FALLBACK_RE.search(last) and len(history_users(history)) >= 2 and FIX_FALLBACK[0] not in said_ai:
            # v119 ผู้ใช้แก้ว่า "ไม่ใช่พี่สาว น้องสาวต่างหาก" แต่ร่างของระบบกฎพูดทวนประโยคแล้วเปลี่ยนเรื่อง -> ขอโทษแล้วชวนเล่าต่อ
            return {**result, "reply_text": "\n\n".join(FIX_FALLBACK), "reply_parts": list(FIX_FALLBACK), "route": "fallback",
                    "fallback_reason": why, "llm_ms": ms, "conf_reason": "v119:correct"}
        return {**result, "route": "fallback", "fallback_reason": why, "llm_ms": ms, "conf_reason": "v47"}
    got = ground_new(got, history, known)
    got = cover_check(last, got, known)
    if needs_split(last, got):
        t1 = time.perf_counter()
        got = add_split(got, known, split_events(prov, last))
        meta["split_ms"] = round((time.perf_counter() - t1) * 1000)
        ms = round((time.perf_counter() - t0) * 1000, 1)
    if known and known[0] and len(got.get("issues") or []) == 1 and HEAVIEST_RE.search(last):
        got = dict(got, main=len(known[0]))  # ข้อใหม่ข้อแรก (merge_known เลื่อนเลขให้ถ้าซ้ำ/ตัด)
    got = merge_known(got, known)
    parts = list(got["parts"])
    if (got.get("fixes") or got["want"] == "correct") and CORRECT_MSG_RE.search(last) and not ACK_RE.search(" ".join(parts)):
        parts[0] = "ขอโทษครับ ผมเข้าใจผิดไปเอง " + parts[0]  # v50: ผู้ใช้แก้ความเข้าใจ แต่คำตอบไม่รับรู้ -> ขอโทษสั้นๆ ก่อน
    if SUMMARY_RE.search(last) and got["issues"]:  # ยังไม่มีประเด็นที่จำไว้ (เซิร์ฟเวอร์เพิ่งเปิด) -> สรุปจากที่ LLM แยกได้
        told = any(HEAVIEST_RE.search(t) for t in history_users(history)[:-1])  # ผู้ใช้เคยบอกเองว่าเรื่องไหนหนักสุด
        parts = summary_parts(got["issues"], got["main"] if told else -1)  # v51
    elif not wants_advice(last, draft) and len(history_users(history)) <= 1:
        calm = [p for p in parts if not UNASKED_ADVICE_RE.search(p)]
        if calm and len(" ".join(calm)) >= 40 and len(calm) < len(parts):
            calm = [p for p in calm if not CHOICE_Q_RE.search(p)] or calm[:1]  # v53 ไม่มีวิธีให้เลือกแล้ว
            if not any(QUESTION_RE.search(p) for p in calm[1:]) and len(calm) < 3:
                calm.append(OPEN_Q)
            parts = calm  # v51 ข้อความแรกยังไม่ได้ขอวิธี -> รับฟังก่อน ไม่แนะนำ
    if IDENTITY_Q_RE.search(last) and not IDENTITY_ACK_RE.search(" ".join(parts)):
        parts = [IDENTITY_LINE] + parts[:2]  # v50: ถามว่าคุยกับคนจริงไหม -> บอกตรงๆ ว่าเป็น AI ไม่ใช่หมอ
    parts = no_model_leak(parts)  # v85
    parts = fix_stutter(parts, " ".join(history_users(history)))  # v92
    parts = not_your_fault(parts, history)  # v52
    parts = no_asking_who(parts, history)  # v52
    parts = no_cheer_low_grade(parts, history)  # v71
    parts = no_cheer_eat_risk(parts, history)  # v73
    parts = med_line(parts, last)  # v71
    parts = fix_anger_direction(parts, last)  # v75
    parts = pregnancy_line(parts, history)  # v74
    parts = no_search_offer(parts)  # v94
    parts = honest_fixes(parts, history, last)  # v98
    parts = safety_lines(parts, history)  # v80
    parts = after_crisis(parts, history)  # v87
    parts = plain_question(parts, history)  # v71
    parts = no_known_time_q(parts, history)  # v71
    parts = no_known_subject_q(parts, history)  # v75
    parts = no_known_neg_q(parts, last)  # v82
    parts = pet_wording(parts, history)  # v83
    parts = one_question(parts)  # v71
    parts = [finish_choice_q(p) for p in parts]  # v72
    parts = no_orphan_choice_q(parts)  # v74
    if SHORT_REQ_RE.search(" ".join(history_users(history))):
        parts = parts[:2]  # v81 ผู้ใช้ขอให้ตอบสั้น
    parts = keep_safety(parts, draft)
    parts = third_party_line(parts, history, got)  # v71
    parts = abuse_follow_line(parts, history, got)  # v71
    parts = g2_anchor(parts, last, got["want"])  # g2
    parts = g2_no_where_q(parts, history)  # g2
    parts = g1_polish(parts)  # g1
    parts = g3_keep_question(parts, history, got["want"])  # g3
    remember(history, got["issues"], got["main"])
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        topic, tsrc = (got["topic"], "llm") if got["topic"] else topic_of(got["issues"], got["main"], draft.get("topic"))
    model = os.environ.get("OLLAMA_MODEL", "gemma2:latest") if prov == "ollama" else prov
    if prov == "gemini":
        from .gemini_pool import model as _gm
        model = _gm()  # g1 บันทึกชื่อโมเดล Gemini จริง
    return {**meta, "topic": topic, "topic_source": tsrc if tsrc != "rule" else meta.get("topic_source"),
            "intent": {"advice": "advice", "correct": "correction"}.get(got["want"], meta.get("intent")),
            "reply_text": "\n\n".join(parts), "reply_parts": parts, "route": "llm_understand", "llm_ms": ms,
            "issues": got["issues"], "main_issue": got["main"], "want": got["want"], "dropped": got.get("dropped") or [],
            "issues_from_memory": bool(known), "split_added": got.get("split_added") or [],
            "model_name": f"v120-issues+{prov}", "model_version": model}
