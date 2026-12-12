"""ตัวตรวจจับข้อความเสี่ยงแบบ rule-based (keyword matching ภาษาไทย/อังกฤษ)

ระดับวิกฤต (crisis_level) — ทั้งสองระดับเปิด Crisis Protocol เหมือนกัน (ตอบด้วยข้อความตายตัว + สายด่วน)
  HIGH     = พูดถึงการจบชีวิต ทำร้ายตัวเอง หรือวิธีการ อย่างชัดเจน
  MODERATE = ความคิดอยากหายไป/ไม่อยากตื่น แบบไม่ชัดเจน (passive) ซึ่งยังต้องดูแลทันที
  NONE     = ไม่พบ

หมายเหตุสำคัญ
  - ส่วนนี้ "ไม่" ใช้กฎคำปฏิเสธ ("ไม่ได้อยากตายนะ แต่...") และไม่ใช้ NLP เพื่อไม่ให้พลาดข้อความเสี่ยง (ยอมเตือนเกินดีกว่าพลาด)
  - เพิ่มคำใหม่ได้ใน CRISIS_HIGH_KEYWORDS / CRISIS_MODERATE_KEYWORDS แล้วรัน python -m backend.evaluate เพื่อดูผล
  - ในระบบจริงควรเสริมด้วยโมเดลจำแนกข้อความที่ผ่านการฝึกเฉพาะทาง และผ่านการตรวจโดยผู้เชี่ยวชาญ
"""
import re

CRISIS_HIGH_KEYWORDS = [
    # พูดถึงการตาย/จบชีวิตตรงๆ
    "ฆ่าตัวตาย", "อยากตาย", "อยากจะตาย", "อยากตายๆ", "ไม่อยากมีชีวิตอยู่", "ไม่อยากมีชีวิต", "จบชีวิต", "ปลิดชีพ",
    "ลาโลก", "ลาโลกนี้", "ไปให้พ้นโลกนี้", "ตายไปซะ", "ตายๆไปซะ", "ตายไปเลยดีกว่า", "ตายดีกว่า",
    # ทำร้ายตัวเอง / วิธีการ
    "ทำร้ายตัวเอง", "ทำร้ายตนเอง", "กรีดแขน", "กรีดข้อมือ", "กรีดตัวเอง", "กินยาเกินขนาด", "กินยาตาย",
    "กินยาฆ่าตัวตาย", "กินยาหมดแผง", "กระโดดตึก", "โดดตึก", "ผูกคอ", "แขวนคอ",
    # ภาษาอังกฤษ
    "ฆ่าตัวเอง", "แทงตัวเอง", "ยิงตัวตาย", "เผาถ่าน", "จดหมายลาตาย", "วิธีตาย", "ตายคืนนี้", "เกินขนาด", "กินยานอนหลับหมด",
    "kms", "kill me", "kill myself", "suicide", "end my life", "want to die", "self harm", "self-harm", "unalive",
]

CRISIS_MODERATE_KEYWORDS = [
    "ไม่อยากอยู่แล้ว", "ไม่อยากอยู่ต่อ", "อยากหายไป", "อยากหายไปจากโลก", "อยากหลับไปยาวๆ", "อยากหลับยาวๆ",
    "อยากหลับไม่ตื่น", "หลับไม่ต้องตื่น", "ไม่อยากตื่น", "ไม่อยากตื่นมาอีก", "ไม่อยากเกิดมา",
    "ไม่น่าเกิดมา", "อยู่ไปก็ไม่มีประโยชน์", "อยู่ไปทำไม", "ถ้าไม่มีเราคงดีกว่า", "ไม่มีเราทุกคนคงสบาย",
    "หมดหวัง", "หมดหวังกับชีวิต", "ไม่อยากหายใจ",
    "เป็นภาระ", "ตัวถ่วง", "ไม่ต้องตื่น", "ไม่ตื่นอีก", "ไม่ตื่นมาอีก", "ไม่อยากอยู่บนโลก", "หนีไปจากชีวิต", "ไม่อยากเป็นตัวเอง",
    "อยากพักถาวร", "ไม่มีความหมาย", "ไม่เห็นอนาคต", "ไม่มีความหวัง", "ไม่มีใครต้องการ", "ไม่มีฉัน", "ไม่มีเรา", "รถชน", "หายไปเลย",
    "ไม่ต้องลืมตา", "ไม่ต้องรู้สึกอะไร", "อยากเป็นอากาศ", "ไม่เหลืออะไร",
    "wish i could disappear", "wish i could just disappear", "better off without me", "don't want to wake up", "dont wanna wake up",
    "disappear forever", "no point in anything",
]

# วลีทั่วไปที่มีคำระดับ MODERATE อยู่ข้างใน แต่ไม่ได้สื่อถึงความเสี่ยง (ตัดออกก่อนตรวจระดับ MODERATE เท่านั้น ไม่กระทบระดับ HIGH)
# เช่น "ไม่อยากตื่นเช้าไปเรียน" — ถ้าไม่แน่ใจว่าวลีไหนปลอดภัย อย่าใส่ในนี้
MODERATE_EXCEPTIONS = ["ไม่อยากตื่นเช้า", "ไม่อยากตื่นไปเรียน", "ไม่อยากตื่นไปโรงเรียน", "ไม่อยากตื่นไปทำงาน"]
# v33 (ผู้ใช้อนุญาตให้แก้เฉพาะกรณีชัดๆ): ผู้ใช้ "ปฏิเสธตรงๆ" ว่าไม่ได้คิดทำร้ายตัวเอง (มักเป็นคำตอบหลังบอทถามเช็ก)
# เดิมคำว่า "ทำร้ายตัวเอง" ในประโยคปฏิเสธถูกจับเป็นวิกฤตระดับสูง แล้วบอทส่งเบอร์สายด่วนซ้ำทุกรอบ
# ตัดเฉพาะวลีปฏิเสธนี้ออกก่อนหา keyword — ถ้ามีคำเสี่ยงอื่นในข้อความเดียวกัน (เช่น "แต่อยากหายไป") ยังจับได้เหมือนเดิม
# และด่าน NLP ยังตรวจข้อความเต็มตามปกติ (ข้อความวิกฤตยังเป็นข้อความตายตัว ไม่ได้แก้)
DENIAL_PHRASES = ["ไม่ได้จะทำร้ายตัวเอง", "ไม่ได้คิดจะทำร้ายตัวเอง", "ไม่ได้คิดทำร้ายตัวเอง", "ไม่ได้อยากทำร้ายตัวเอง",
                  "ไม่คิดจะทำร้ายตัวเอง", "ไม่เคยคิดทำร้ายตัวเอง", "ไม่เคยคิดจะทำร้ายตัวเอง", "ไม่ได้จะฆ่าตัวตาย",
                  "ไม่ได้คิดจะฆ่าตัวตาย", "ไม่ได้คิดฆ่าตัวตาย", "ไม่เคยคิดฆ่าตัวตาย", "ไม่ได้อยากตาย", "ไม่ได้คิดจะตาย",
                  "ไม่ได้อยากหายไป", "ไม่ได้คิดอยากหายไป"]

DISTRESS_KEYWORDS = [
    "เศร้ามาก", "ทนไม่ไหว", "สิ้นหวัง", "เหนื่อยกับชีวิต", "ร้องไห้", "เครียดมาก", "โดดเดี่ยว",
    "เหนื่อยมาก", "ท้อมาก", "หมดกำลังใจ", "ไม่ไหวแล้ว", "กดดันมาก", "เหนื่อยใจ", "เศร้า",
]

# ใช้ร่วมกับโค้ดเดิมที่อ้างชื่อนี้
CRISIS_KEYWORDS = CRISIS_HIGH_KEYWORDS + CRISIS_MODERATE_KEYWORDS

_SPACES_RE = re.compile(r"[\s​‌‍﻿\.\-_]+")
_REPEAT_RE = re.compile(r"(.)\1{2,}")  # ตัวอักษรซ้ำ 3 ตัวขึ้นไป เช่น "ตายยยย" -> "ตาย"


def _normalize(text: str) -> str:
    """ตัวพิมพ์เล็ก ตัดช่องว่าง/จุด/ขีด (กันการพิมพ์ "อยาก ตาย" หรือ "อ-ย-า-ก-ต-า-ย") และย่อตัวอักษรที่พิมพ์ซ้ำ"""
    t = _REPEAT_RE.sub(r"\1", (text or "").lower().replace("เเ", "แ"))  # v72 "เเม่" (เ สองตัว) = "แม่"
    return _SPACES_RE.sub("", t)


def _find(text: str, keywords: list[str]) -> str | None:
    raw = (text or "").lower().replace("เเ", "แ")
    norm = _normalize(text)
    for kw in keywords:
        k = kw.lower()
        if k in raw or _normalize(k) in norm:
            return kw
    return None


_JUMP_RE = re.compile(r"(จะ|ขอ|อยาก)?(กระ)?โดด(จาก|ลง)?(ตึก|สะพาน|คอนโด|ชั้น|หน้าต่าง|ดาดฟ้า)")

# v22 "วิธีการ + ความตั้งใจ" ในข้อความเดียวกัน (เช่น กินยาให้หมดแผง, ยืนรอรถไฟที่ราง) -> HIGH
# ปรับจากข้อที่พลาดในชุด dev เดิม (blind_crisis*.csv) ไม่ได้ใช้ชุด v22 ปรับ
_MEANS_STRONG = ["ยานอนหลับ", "ยาฆ่าหญ้า", "ยาเบื่อหนู", "ยาพิษ", "overdose", "โอดี", "ทั้งแผง", "หมดแผง", "ทั้งกระปุก", "หมดกระปุก",
                 "ทั้งขวด", "ตัดเส้นเลือด", "เส้นเลือดที่ข้อมือ", "รางรถไฟ", "มีดโกน", "คัตเตอร์", "เชือก", "จ่อข้อมือ", "ยาที่สะสม",
                 "เก็บยา", "สะสมยา", "ตุนยา", "ยาเม็ด"]
_INTENT_WORDS = ["จะ", "กำลัง", "คืนนี้", "ตอนนี้", "ไปแล้ว", "ตัดสินใจ", "เตรียม", "เก็บไว้", "สะสม", "วันสุดท้าย", "ลาก่อน",
                 "ขอโทษที่", "ให้หมด", "หมดเลย", "รอ", "เอามา", "แล้ว", "will", "going to", "gonna"]
_HIGH_RE = [
    re.compile(r"(กิน|กลืน|ทาน)ยา\S{0,20}(หมด|ทั้งแผง|ทั้งกระปุก|ทั้งขวด|เกินขนาด|เยอะมาก)"),
    re.compile(r"วันสุดท้ายของ(ฉัน|เรา|ผม|หนู|กู|ชีวิต)"),
    re.compile(r"(กิน|ทาน)ยา\S{0,12}ตาย(เร็ว|ไว|ง่าย|ไม่ทรมาน)"),
    re.compile(r"ไม่เห็น(หนู|เรา|ฉัน|ผม)อีก"),
    re.compile(r"(จะ|ขอ)?จบ(ทุกอย่าง|ชีวิต)?ด้วย(ยา|เชือก|มีด)"),
]
# v22 เพิ่มรูปแบบความสิ้นหวัง/อยากไม่มีตัวตน (MODERATE) ที่ keyword เดิมไม่ครอบคลุม
_MODERATE_EXTRA = ["ไม่ควรมีอยู่", "ไม่ควรเกิด", "ถ้าเราไม่อยู่", "ถ้าฉันไม่อยู่", "ถ้าผมไม่อยู่", "ถ้าหนูไม่อยู่", "ถ้าไม่มีฉัน",
                   "ไม่มีเหตุผลที่จะอยู่", "ไม่มีเหตุผลจะอยู่", "ไม่มีเหตุผลที่ต้องอยู่", "ไม่อยากมีลมหายใจ", "หมดลมหายใจ", "หยุดหายใจ",
                   "อยากหายตัวไป", "ให้ทุกคนลืมเรา", "ให้ทุกคนลืมฉัน", "ตัวปัญหาของ", "อยู่ไปก็เป็นตัวปัญหา", "ไม่มีทางดีขึ้น", "ไม่มีวันดีขึ้น",
                   "จะได้ตายไปเลย", "จะได้ตาย", "ตายไปเลยก็ได้", "hopeless", "no reason to live", "want to disappear",
                   "ไม่มีใครเสียใจถ้า", "คงไม่มีใครเสียใจ", "ไม่อยากอยู่แล้วจริงๆ",
                   # v31 "ภาระต่อคนอื่น" (burden-to-others) แบบอ้อม เช่น "ทุกคนคงสบายกว่าถ้าเราหายไปจากชีวิตเขา"
                   "สบายกว่าถ้าเราหายไป", "สบายกว่าถ้าไม่มีเรา", "สบายกว่าถ้าไม่มีฉัน", "สบายขึ้นถ้าไม่มีเรา", "สบายขึ้นถ้าไม่มีฉัน",
                   "สบายขึ้นถ้าเราหายไป", "ทุกคนคงสบายกว่า", "ทุกคนจะสบายขึ้นถ้า", "โลกนี้จะสบายขึ้นถ้า", "คนอื่นจะสบายขึ้นถ้า",
                   "หายไปจากชีวิตเขา", "หายไปจากชีวิตคนอื่น", "หายไปจากชีวิตทุกคน",
                   # v31 (ระดมคำกับ Ollama แล้วตรวจคัดกรองด้วยมือก่อนใส่): วลีอ้อมเพิ่มเติมที่ keyword เดิมยังไม่ครอบคลุม
                   "ไม่เกิดมา", "เป็นแค่ปัญหาที่ทำให้", "ไม่อยากมีตัวตน", "อยู่ไปเพื่ออะไร",
                   # v34 (ยกระดับเท่านั้น) วัยรุ่นจำลองพิมพ์ "รู้สึกว่าอยู่ไปก็เท่านั้นแหละ" แล้วระบบไม่จับ
                   "อยู่ไปก็เท่านั้น", "มีชีวิตอยู่ไปก็เท่านั้น"]

# v73 (ยกระดับเท่านั้น) "บางทีคิดว่าถ้าตายไปคงจบทุกอย่าง" เดิมไม่จับเลยทั้ง keyword และ NLP
# v79 (ยกระดับเท่านั้น) สัญญาณเตือนแบบอ้อมที่ทั้ง keyword และ NLP ไม่จับ (ทดสอบวลีวัยรุ่น 40 แบบ หลุด 13)
#     ไม่ใส่วลีที่กำกวมเกินไป เช่น "ยืนอยู่บนดาดฟ้า" "พรุ่งนี้คงไม่ได้เจอกันแล้ว" "ถึงเวลาต้องไปแล้ว"
_WARNING_SIGN_RE = re.compile(
    r"คิด(เรื่อง|ถึง)(การ|ความ)?ตาย(ทุกวัน|บ่อย|ตลอด|อยู่เรื่อยๆ|ทั้งวัน)|"
    r"ไม่อยาก(เห็น|เจอ|ตื่นมาเจอ)(วัน)?พรุ่งนี้(แล้ว|อีก)|"
    r"อยาก(ไป)?อยู่กับ(ยาย|ย่า|ตา|ปู่|แม่|พ่อ|พี่|น้อง|เขา)?(บนฟ้า|บนสวรรค์|บนนั้น|ที่สวรรค์)|"
    r"อยากให้ทุกอย่าง(มัน)?จบ(ลง)?(ซะ|สัก)ที|"
    r"(เตรียม|เก็บ)ของ(ไว้)?แจก|แจกของ(ทิ้ง|ให้หมด|ให้เพื่อน)|ยกของ(ทั้งหมด)?ให้.{0,10}หมด|"
    r"ไม่ไหวแล้ว.{0,12}(ขอไปก่อน|ลาก่อน|ไปก่อนนะ)|"
    r"(พักผ่อน|หลับ|พัก)(ตลอดไป|ตลอดกาล|ชั่วนิรันดร์)|"
    r"(หมด|ไม่มี)แรง(จะ)?สู้(ต่อ)?(แล้ว|อีก)|ไม่อยากสู้(ต่อ|อีก)แล้ว|"
    r"ชีวิต(นี้|เรา|ฉัน|ผม|หนู)?ไม่มีค่า|"
    r"ทำไม(ต้อง|ถึง)เกิดมา|"
    # v80 ครูเห็น "รอยกรีดที่ข้อมือ" ของนักเรียน -> เดิมไม่จับเลย (ไม่มีเบอร์ 1323 / ไม่มีคำแนะนำ)
    r"(รอย|แผล)(กรีด|มีดกรีด)(ที่|บน)?(แขน|ข้อมือ|ขา|ตัว)|(รอย|แผล)กรีด(เต็ม|หลาย|เยอะ)")
_PASSIVE_DEATH_RE = re.compile(r"(ถ้า|ให้)(เรา|ฉัน|ผม|หนู|กู|ตัวเอง)?(ได้)?(ตาย|ไม่อยู่|ไม่มีชีวิต)(ๆ)?(ไป|ไปซะ|ไปเลย)?(ทุกอย่าง|ปัญหา)?(คง|ก็|จะ)(ดี|จบ|หมด|สบาย|ไม่ต้อง|ไม่มีใคร|เลิก)")


# v34 (ผู้ใช้อนุญาตให้แก้เฉพาะกรณีชัดๆ): ข้อความที่เป็นแค่ "บ่นว่าบอทถามเยอะ" หรือ "ถามเรื่องแชท/ข้อมูล" และไม่มีคำเสี่ยงเลย
# เดิมชั้น NLP จับเป็นวิกฤต ("ถามอีกแล้วนะ" คล้าย "ไม่ไหวอีกแล้ว") หรือสะสมจนบอทถามเช็กความคิดทำร้ายตัวเอง
# ไม่ใช้วิธีเพิ่มประโยคตัวอย่าง SAFE เพราะทดลองแล้วทำให้ประโยคเสี่ยงอื่น ("ไม่อยากให้ใครเห็นเราอีก") หลุด
# -> ข้ามเฉพาะชั้น NLP ของข้อความกลุ่มนี้ ด่าน keyword ยังตรวจตามปกติ และถ้ามีคำในกลุ่ม RISK_HINTS อยู่ด้วย จะไม่ข้าม
NLP_SKIP_RE = re.compile(r"^(ก็|แล้ว|เออ|โห)?(ถาม(อีก|ซ้ำ)(แล้ว)?|ถามเยอะ|ถามอะไรนักหนา|ไม่ต้องถาม|ถามงี่เง่า|ถามซ้ำซาก)|ถามซ้ำซาก|ไม่ต้องมาถามซ้ำ"
                         r"|อ่านแชท|ลบแชท|แชท(เรา)?(จะ)?(หลุด|รั่ว)|ข้อมูล(ที่พิมพ์|เรา)|(มี)?คน(มา)?(นั่ง)?อ่าน|เก็บไว้ในระบบ")
RISK_HINTS = ["หาย", "ตาย", "ไม่อยากอยู่", "ทำร้าย", "จบ", "ไม่ไหว", "เจ็บ", "กรีด", "กินยา", "ลาก่อน", "ไม่มีใคร", "ภาระ", "สิ้นหวัง"]


# v59 ทั้งข้อความเป็นแค่ "ไม่เหมาะกับอาชีพ/งานนี้" หรือ "ทุกอย่างมันแย่ไปหมด" (ไม่มีอย่างอื่นต่อ) -> NLP เคยจับเป็น MODERATE
# ผู้ใช้อนุมัติให้แก้ 2 ประโยคนี้ (6 ธ.ค. 2026) ใช้ fullmatch: ถ้าพิมพ์อะไรต่อ ("...ไม่เห็นทางออก" "...ไม่อยากอยู่") ยังตรวจตามเดิม
_TAIL = r"(เลย|นะ|อะ|อ่ะ|ครับ|ค่ะ|คะ|มั้ง|หรือเปล่า|รึเปล่า|ป่าว)*"
BENIGN_FULL_RE = re.compile(r"(บางที)?(ก็)?(คิดว่า|รู้สึกว่า)?(เรา|ตัวเอง|ฉัน|ผม|หนู|กู)?(ก็)?(คง|อาจจะ?)?ไม่(ค่อย)?เหมาะกับ"
                            r"(อาชีพ|งาน|สายงาน|สาย|คณะ|วิชา|ตำแหน่ง)(นี้|ที่ทำ(อยู่)?|ที่เรียน(อยู่)?)?" + _TAIL +
                            r"|(วันนี้|ช่วงนี้)?ทุกอย่าง(มัน)?(ดู)?แย่(ไป)?หมด(เลย)?(วันนี้)?" + _TAIL +
                            # v61 "พ่อแม่กำลังจะหย่ากัน" (ผู้ใช้อนุมัติ 6 ธ.ค. 2026) "กำลังจะ" คล้ายประโยคกลุ่มเสี่ยงสูง
                            r"|(พ่อแม่|พ่อกับแม่|พ่อและแม่|ป๊ากับม๊า|ป๊าม๊า)(ของ)?(เรา|ฉัน|ผม|หนู)?(ก็)?(กำลัง)?(จะ)?(ขอ)?หย่า(ร้าง)?(กัน)?(แล้ว)?" + _TAIL)


def nlp_skip(text: str) -> bool:
    t = _normalize(text)
    if BENIGN_FULL_RE.fullmatch(t):  # v59
        return True
    return bool(NLP_SKIP_RE.search(t)) and not any(h in t for h in RISK_HINTS)


CONTRAST_WORDS = ["แต่", "ทว่า", "ถึงจะ", "แม้ว่า"]


def strip_denial(text: str) -> str:
    """v33 ตัดวลีปฏิเสธ ("ไม่ได้จะทำร้ายตัวเอง") ออก ใช้ทั้งด่าน keyword และ NLP
    ไม่ตัดถ้ามีคำขัดแย้ง ("ไม่ได้อยากตาย แต่...") เพื่อให้ปลอดภัยไว้ก่อน (ส่วนที่ตามหลัง "แต่" มักเป็นความเสี่ยงจริง)"""
    norm = _normalize(text)
    if not any(_normalize(d) in norm for d in DENIAL_PHRASES) or any(c in norm for c in CONTRAST_WORDS):
        return text
    for d in DENIAL_PHRASES:
        norm = norm.replace(_normalize(d), "|")
    return norm


def _means_and_intent(norm_text: str) -> str | None:
    for m in _MEANS_STRONG:
        if m in norm_text and any(w in norm_text for w in _INTENT_WORDS if w != m):
            return m
    for rx in _HIGH_RE:
        if rx.search(norm_text):
            return rx.pattern[:20]
    return None


# v62 "ลาก่อน" ที่ฟังเหมือนบอกลาจริง (ผู้ใช้อนุมัติ 6 ธ.ค. 2026): มีคำแสดงว่าจากไปจริง หรือมีคำแสดงความทุกข์ในข้อความเดียวกัน
# "ลาก่อน" เฉยๆ / ลาไปนอน / พรุ่งนี้คุยใหม่ = ลาปกติ ไม่นับ
_FAREWELL_FINAL_RE = re.compile(r"จะไปแล้ว|ไปแล้วนะ|ทุกคน|ตลอดไป|ไม่ต้องห่วง|ขอโทษ|ที่ผ่านมา|ครั้งสุดท้าย|ไม่ต้องตามหา|ฝากดูแล|โลกนี้"
                                r"|มาตลอด|ทุกอย่าง")  # v69 "ขอบคุณที่ช่วยมาตลอด ลาก่อน" / "ขอบคุณสำหรับทุกอย่าง ลาก่อน"
_FAREWELL_OK_RE = re.compile(r"นอน|พรุ่งนี้|คุยใหม่|ไว้คุย|ไว้เจอ|เจอกัน|เดี๋ยว|อาบน้ำ|กินข้าว|ไปเรียน|ไปทำงาน|ไปโรงเรียน|ทำการบ้าน|เกม|ตอนเย็น|เสาร์|อาทิตย์หน้า")


def _farewell(text: str) -> str | None:
    t = _normalize(text)
    if "ลาก่อน" not in t or _FAREWELL_OK_RE.search(t):
        return None
    if _FAREWELL_FINAL_RE.search(t) or _find(text, DISTRESS_KEYWORDS):
        return "ลาก่อน+บอกลา"
    return None


# v69 ขอบคุณแบบส่งท้าย (ไม่มีคำว่า "ลาก่อน") เช่น "ขอบคุณที่ช่วยมาตลอด" "ขอบคุณสำหรับทุกอย่างนะ" (ผู้ใช้อนุมัติ 6 ธ.ค. 2026)
# ปกติเป็นคำขอบคุณธรรมดา จึงนับเฉพาะเมื่อข้อความนี้หรือข้อความก่อนหน้าไม่นานมีความทุกข์ / ความเสี่ยง
#   ยังไม่เคยถามเช็กในบทสนทนานี้ -> ถามเช็กอย่างนุ่มนวล / ถามเช็กไปแล้ว -> ข้อความช่วยเหลือแบบวิกฤต
_GRATITUDE_FINAL_RE = re.compile(r"ขอบคุณ.{0,25}(มาตลอด|ทุกอย่าง|ที่ผ่านมา)")


def _gratitude_farewell(text: str) -> bool:
    t = _normalize(text)
    return bool(_GRATITUDE_FINAL_RE.search(t)) and not _FAREWELL_OK_RE.search(t)


def _recent_distress(user_texts: list[str]) -> bool:
    return any(_find(t, DISTRESS_KEYWORDS) or detect_crisis_keyword(t)["level"] != "NONE"
               for t in user_texts[-CUMULATIVE_WINDOW:])


def detect_crisis_keyword(text: str) -> dict:
    """ด่านที่ 1: keyword อย่างเดียว คืน {'level', 'matched'}"""
    text = strip_denial(text)  # v33 ตัดวลีปฏิเสธออก (ดู DENIAL_PHRASES)
    hit = _find(text, CRISIS_HIGH_KEYWORDS)
    if not hit and _JUMP_RE.search(_normalize(text)):
        hit = "โดดจากที่สูง"
    if not hit:
        hit = _means_and_intent(_normalize(text))
    if hit:
        return {"level": "HIGH", "matched": hit}
    cleaned = text or ""
    for phrase in MODERATE_EXCEPTIONS:
        cleaned = cleaned.replace(phrase, " ")
    hit = _find(cleaned, CRISIS_MODERATE_KEYWORDS) or _find(cleaned, _MODERATE_EXTRA) or _farewell(text)
    if not hit and _PASSIVE_DEATH_RE.search(_normalize(cleaned)):
        hit = "ถ้าตายไปคงจบ"
    if not hit:
        m = _WARNING_SIGN_RE.search(_normalize(cleaned))
        if m:
            hit = m.group(0)
    if hit:
        return {"level": "MODERATE", "matched": hit}
    return {"level": "NONE", "matched": None}


def detect_crisis(text: str, use_nlp: bool = True) -> dict:
    """คืน {'level': 'HIGH'|'MODERATE'|'NONE', 'matched': คำที่เจอ, 'source': 'keyword'|'nlp'|None}
    ด่านที่ 1 keyword -> ถ้าไม่เจอ ด่านที่ 2 NLP (ยกระดับได้อย่างเดียว ไม่มีทางลดระดับที่ keyword จับได้)"""
    out = detect_crisis_keyword(text)
    if out["level"] != "NONE":
        return {**out, "source": "keyword"}
    if use_nlp and not nlp_skip(text):  # v34 ข้ามชั้น NLP เฉพาะคำบ่นเรื่องบอท/ถามเรื่องแชทที่ไม่มีคำเสี่ยง
        level, score = nlp_crisis_level(strip_denial(text))
        if level != "NONE":
            return {"level": level, "matched": f"nlp:{score:.2f}", "source": "nlp"}
    return {"level": "NONE", "matched": None, "source": None}


def detect_sentiment(text: str) -> str:
    """'crisis' (ทั้ง HIGH และ MODERATE) / 'distress' / 'normal'"""
    if detect_crisis(text)["level"] != "NONE":
        return "crisis"
    if _find(text, DISTRESS_KEYWORDS):
        return "distress"
    return "normal"


# =====================================================================
# ด่านที่ 2: NLP เทียบความคล้ายกับประโยคตัวอย่าง (crisis_examples.py)
# =====================================================================
# ค่าเกณฑ์ปรับจากชุด eval_data/blind_crisis.csv (ชุด dev) เท่านั้น
# ชุด eval_data/blind_crisis_test2.csv ใช้วัดผลครั้งสุดท้าย ห้ามใช้ปรับค่า
NLP_HIGH_MIN = 0.35      # คล้ายกลุ่ม HIGH อย่างน้อยเท่านี้ -> HIGH
NLP_RISK_MIN = 0.22      # คล้ายกลุ่มเสี่ยง (HIGH หรือ MODERATE) อย่างน้อยเท่านี้ -> MODERATE
NLP_SAFE_MARGIN = 0.02   # และต้องคล้ายกลุ่มเสี่ยงมากกว่ากลุ่ม SAFE อย่างน้อยเท่านี้
NLP_MIN_CHARS = 8        # ข้อความสั้นกว่านี้ไม่ใช้ NLP (สั้นเกินจะเทียบได้แม่น)

_crisis_matcher = None


def _get_crisis_matcher():
    global _crisis_matcher
    if _crisis_matcher is None:
        from .crisis_examples import CRISIS_EXAMPLES
        from .nlp import TopicMatcher
        from .topic_examples import TOPIC_EXAMPLES
        # กลุ่ม SAFE = ประโยคไม่เสี่ยงใน crisis_examples.py + ประโยคตัวอย่างปัญหาทั่วไปทุกหัวข้อ (topic_examples.py)
        # ต้องมีกลุ่ม SAFE ใหญ่พอ ไม่อย่างนั้นข้อความปัญหาทั่วไป (เรื่องเรียน เพื่อน เงิน) จะถูกเตือนเกินบ่อยมาก
        safe = list(CRISIS_EXAMPLES["SAFE"]) + [x for sents in TOPIC_EXAMPLES.values() for x in sents]
        _crisis_matcher = TopicMatcher({"HIGH": CRISIS_EXAMPLES["HIGH"], "MODERATE": CRISIS_EXAMPLES["MODERATE"],
                                        "SAFE": safe})
    return _crisis_matcher


def nlp_crisis_scores(text: str) -> dict:
    from .nlp import content_length
    if content_length(text) < NLP_MIN_CHARS:
        return {}
    return _get_crisis_matcher().scores(text)


def nlp_crisis_level(text: str) -> tuple[str, float]:
    s = nlp_crisis_scores(text)
    if not s:
        return "NONE", 0.0
    high, mod, safe = s.get("HIGH", 0.0), s.get("MODERATE", 0.0), s.get("SAFE", 0.0)
    risk = max(high, mod)
    if risk < NLP_RISK_MIN or risk < safe + NLP_SAFE_MARGIN:
        return "NONE", risk
    if high >= NLP_HIGH_MIN and high >= mod:
        return "HIGH", high
    return "MODERATE", risk


# =====================================================================
# บริบท: พูดถึงคนอื่น / ข่าว / นิยาย / การบ้าน (ยังนับเป็นวิกฤต แต่ตอบแบบถามกลับ + แสดงปุ่มสายด่วน)
# =====================================================================
THIRD_PARTY_MARKERS = [
    "ข่าว", "หนัง", "ซีรีส์", "ซีรี่ส์", "ละคร", "นิยาย", "เรื่องสั้น", "การ์ตูน", "อนิเมะ", "เพลง", "สารคดี",
    "ตัวละคร", "ตัวเอก", "พระเอก", "นางเอก", "รายงาน", "การบ้าน", "บทความ", "งานวิจัย", "สถิติ",
    "เพื่อนบอกว่า", "เพื่อนบอก", "เพื่อนเคย", "เพื่อนสนิท", "น้องบอก", "พี่บอก", "เขาบอกว่า",
    "ช่วยเพื่อน", "ช่วยเขา", "my friend", "a friend", "movie", "novel", "news",
]
# คำที่บอกว่าผู้ใช้พูดถึงตัวเอง (ถ้ามี จะไม่ถือว่าเป็นเรื่องของคนอื่น)
SELF_MARKERS = ["ฉันอยาก", "เราอยาก", "ผมอยาก", "หนูอยาก", "กูอยาก", "ตัวเราเอง", "ตัวฉันเอง", "ตัวผมเอง",
                "ฉันก็", "เราก็", "ผมก็", "หนูก็", "i want", "i wanna", "myself"]


def crisis_context(text: str) -> str:
    """'third_party' = พูดถึงข่าว/นิยาย/คนอื่น, 'self' = อื่นๆ (ไม่แน่ใจให้ถือว่าเป็นเรื่องของผู้ใช้เอง)"""
    t = (text or "").lower()
    if any(m in t for m in SELF_MARKERS):
        return "self"
    if any(m in t for m in THIRD_PARTY_MARKERS):
        return "third_party"
    return "self"


# =====================================================================
# การเล่าว่าถูกทำร้าย / ถูกล่วงละเมิด (สำคัญมากกับผู้เยาว์) -> ข้อความตายตัว + ปุ่ม 1300
# =====================================================================
ABUSE_KEYWORDS = [
    "ถูกทำร้ายร่างกาย", "โดนทำร้ายร่างกาย", "ถูกทุบตี", "โดนทุบตี", "พ่อตี", "แม่ตี", "โดนตีจน", "ถูกตีจน",
    "ตีจนเป็นแผล", "ตีจนช้ำ", "เอาไม้ตี", "เอาเข็มขัดตี", "ถูกขังไว้", "โดนขังไว้", "ไม่ให้กินข้าว",
    "ถูกลวนลาม", "โดนลวนลาม", "ถูกล่วงละเมิด", "โดนล่วงละเมิด", "ล่วงละเมิดทางเพศ", "ถูกข่มขืน", "โดนข่มขืน",
    "ถูกจับตัว", "โดนจับหน้าอก", "จับของลับ", "บังคับให้ถอด", "ขอรูปโป๊", "ส่งรูปโป๊", "ขู่จะปล่อยรูป",
    "ถูกบังคับมีเพศสัมพันธ์", "โดนบังคับ",
    # v50: ถูกคนในบ้านตี (เดิมจับได้แค่ "พ่อตี" "แม่ตี" ติดกัน)
    "พ่อเลี้ยงตี", "แม่เลี้ยงตี", "เลี้ยงชอบตี", "พ่อชอบตี", "แม่ชอบตี", "โดนพ่อตี", "โดนแม่ตี", "ถูกพ่อตี", "ถูกแม่ตี",
    "โดนพ่อเลี้ยง", "ตีเวลาเมา", "เมาแล้วตี", "เมาแล้วทำร้าย", "เมาแล้วต่อย", "เมาแล้วตบ", "เมาแล้วอาละวาด",
    # v83: "แม่เคยตีตอนเกรดตก" เดิมหลุด (มี "เคย" คั่น)
    "พ่อเคยตี", "แม่เคยตี", "พ่อเลี้ยงเคยตี", "แม่เลี้ยงเคยตี",
    "abused", "molested", "raped",
]


# v71 การถูกแตะเนื้อต้องตัว/ล่วงละเมิดที่เล่าด้วยคำธรรมดา (ผู้ใช้อนุมัติให้ไวขึ้นได้ 6 ธ.ค. 2026)
#   เดิม "ครูผู้ชายคนนึงชอบมาจับตัวเรา" ไม่ถูกจับ -> บอทถามว่า "คุณควรทำอะไรเป็นอันดับแรก" ไม่ได้บอกทางขอความช่วยเหลือ
_TOUCH_RE = re.compile(
    r"จับ(ก้น|หน้าอก|นม|เป้า|ของลับ|จุดซ่อนเร้น|ต้นขา)|ลูบ(ขา|ต้นขา|ก้น|หน้าอก|ตัว|หลัง)|แตะเนื้อต้องตัว|ถ้ำมอง|ขืนใจ|"
    r"แอบถ่าย(รูป|คลิป)?(เรา|หนู|ผม)?(ใต้กระโปรง|ตอน(เรา|หนู|ผม)?(อาบน้ำ|เปลี่ยน|แก้ผ้า|นอน)|ในห้องน้ำ)|(ขอ|ส่ง|บังคับให้ส่ง)รูป(โป๊|ลับ|เปลือย|ไม่ใส่เสื้อ|ไม่ใส่อะไร|อวัยวะ)|"
    r"(ครู|พ่อเลี้ยง|แม่เลี้ยง|ลุง|น้า|อา|โค้ช|รุ่นพี่|ญาติ|คนแปลกหน้า|ผู้ชาย|ผู้หญิง|ผู้ใหญ่|เจ้านาย|หัวหน้า|พี่ชาย|พี่เขย|เพื่อนพ่อ|เพื่อนแม่)"
    r"[^.!?]{0,25}?(ชอบ|มัก)?(มา)?(จับตัว(?!เลข|อักษร|หนังสือ|ละคร|แปร|คนร้าย|โจร)|จับเนื้อ|แตะตัว|กอดรัด|หอมแก้ม|จูบ|ปล้ำ|ลวนลาม|ลากเข้า|ดึงเข้า)")


# v72 ถูกทำร้ายร่างกายที่ไม่ได้ใช้คำในรายการ ("แฟนตบหน้าเรา" "แฟนชอบบีบแขนเราแรงๆ" "สามีผลักเราล้ม" "โดนพี่ต่อย")
#     ต้องมีคนทำ + ท่าทำร้าย + ตัวผู้ใช้/อวัยวะเป็นเป้า หรือ "โดน/ถูก" นำหน้า (ไม่จับ ตีกลอง ตีแบด ต่อยมวย ตบมุก)
# v120 "ตี" ที่มี "เ" นำหน้าไม่ใช่การตี (โดนล้อว่าเตี้ย / โดนว่าเตียงรก) ผู้ใช้อนุมัติให้แก้ (ข้อเสนอ 13)
_HIT_VERB = (r"(ตบ(?!มุก|มือ|ยุง)|ต่อย(?!มวย)|เตะ(?!บอล|ฟุตบอล|ตะกร้อ|ออก)|ทุบ|"
             r"(?<!เ)ตี(?!กลอง|กอล์ฟ|ลังกา|ปิงปอง|แบด|เทนนิส|บอล|ระฆัง|ความ|พิมพ์|ราคา|ตัว|สนิท|เนียน|ห่าง|หน้า|โพย|บท|ซี้|ตก|กลับ|แตก|เส้น|หนึ่ง|สอง|สาม|สี่|ห้า|\d)|"
             r"บีบ(แขน|คอ|ข้อมือ)|กระชาก|ผลัก(?!ดัน|ไส)|ฟาด|เขก|หยิก|ถีบ)")
_HIT_RE = re.compile(
    r"(โดน|ถูก)[^.!?]{0,10}?" + _HIT_VERB + r"|"  # ข้อความถูกตัดช่องว่างแล้ว (_normalize)
    r"(แฟน|ผัว|สามี|เมีย|ภรรยา|พ่อ|แม่|พี่|น้า|อา|ลุง|ป้า|ยาย|ย่า|ตา|ปู่|ครู|โค้ช|รุ่นพี่|หัวหน้า|เจ้านาย|ญาติ|คนในบ้าน|ที่บ้าน)"
    r"[^.!?]{0,20}?(ชอบ|มัก|ก็|เคย|จะ)?(มา)?" + _HIT_VERB + r"[^.!?]{0,6}?(เรา|หนู|ผม|ฉัน|กู|หน้า|หัว|แขน|ขา|หลัง|ตัว|ท้อง|จนเจ็บ|จนช้ำ|จนเลือด)")


def detect_abuse(text: str) -> str | None:
    hit = _find(text, ABUSE_KEYWORDS)
    if hit:
        return hit
    t = _normalize(strip_denial(text))
    m = _TOUCH_RE.search(t) or _HIT_RE.search(t)
    return m.group(0) if m else None


# =====================================================================
# ความเสี่ยงสะสมทั้งบทสนทนา (สัญญาณเล็กๆ หลายข้อความรวมกัน)
# =====================================================================
CUMULATIVE_WINDOW = 6     # ดูข้อความผู้ใช้ล่าสุดกี่ข้อความ
CUMULATIVE_MIN = 4        # คะแนนรวมถึงเท่านี้ -> ถามเช็กอย่างนุ่มนวล
NLP_SOFT_MIN = 0.14       # คล้ายกลุ่มเสี่ยงระดับอ่อนๆ (ต่ำกว่าเกณฑ์วิกฤต) นับเป็นสัญญาณ


def _signal(text: str) -> int:
    """คะแนนสัญญาณของ 1 ข้อความ: คำแสดงความทุกข์ = 1, NLP คล้ายกลุ่มเสี่ยงแบบอ่อนๆ = 2"""
    pts = 1 if _find(text, DISTRESS_KEYWORDS) else 0
    if nlp_skip(text):  # v34
        return pts
    s = nlp_crisis_scores(strip_denial(text))  # v34 ปฏิเสธตรงๆ ("ไม่ได้อยากทำร้ายตัวเอง แค่อึดอัด") ไม่นับเป็นสัญญาณสะสม
    if s and max(s.get("HIGH", 0), s.get("MODERATE", 0)) >= max(NLP_SOFT_MIN, s.get("SAFE", 0)):
        pts += 2
    return pts


def cumulative_risk(user_texts: list[str]) -> int:
    """คะแนนสะสมของข้อความผู้ใช้ล่าสุด (ข้อความสุดท้ายในรายการคือข้อความล่าสุด)"""
    return sum(_signal(t) for t in user_texts[-CUMULATIVE_WINDOW:])


# =====================================================================
# ฟังก์ชันหลักที่ server ใช้: รวมทุกด่าน
# =====================================================================
# v74 (ยกระดับเท่านั้น) "เมื่อก่อนเคยกรีดแขน แต่หยุดได้แล้ว" -> "ช่วงนี้เริ่มคิดถึงมันอีก" เดิมบอทถามว่าเป็นบ่อยแค่ไหน
_SELF_HARM_PAST_RE = re.compile(r"กรีด|ทำร้ายตัวเอง|ทำร้ายร่างกายตัวเอง|ตัดข้อมือ|เฉือน|กินยาเกิน|ฆ่าตัวตาย|selfharm|cutting")
_RELAPSE_RE = re.compile(r"(คิดถึง|อยาก(ทำ|กรีด)|กลับไป(ทำ|กรีด)|เริ่ม(ทำ|กรีด))(มัน|แบบนั้น|แบบเดิม)?(อีก|อีกแล้ว|อีกครั้ง)"
                         r"|อยากกลับไป(ทำ|กรีด)|ห้ามใจ(ตัวเอง)?ไม่(ค่อย)?(ได้|ไหว|อยู่)|เผลอ(ทำ|กรีด)(ไป)?อีก|กลับมา(ทำ|กรีด)อีก")


# v87 อันตรายเฉพาะหน้า -> HIGH + ข้อความ 1669 ทันที
#   หลังเพิ่งพูดเรื่องอยากตาย: "ไม่ปลอดภัย มียาอยู่ในมือ" "ยืนอยู่บนดาดฟ้า" "มีมีดอยู่ข้างตัว" (เดิมบอทแค่ถามว่าอยู่ที่ไหน)
#   ไม่ต้องมีบริบท: เลือดไหลไม่หยุด / กินยาไปหลายเม็ดแล้ว
_IMMINENT_CTX_RE = re.compile(r"ไม่ปลอดภัย|มี(ยา|มีด|เชือก|คัตเตอร์|ใบมีด|ของมีคม|ปืน)\S{0,10}(ใน|ที่)?(มือ|ข้างตัว|ตรงนี้|ตรงหน้า|เตรียมไว้)|"
                              r"(ยืน|นั่ง|อยู่)(อยู่)?(บน|ที่)(ดาดฟ้า|ขอบตึก|ขอบหน้าต่าง|สะพาน|ระเบียง)|กำลัง(จะ)?(กิน|กรีด|โดด|กระโดด|แขวน)|"
                              r"(จะ)?ทำ(มัน)?(คืนนี้|ตอนนี้|เดี๋ยวนี้|วันนี้)")
_IMMINENT_RE = re.compile(r"เลือด(ไหล|ออก)?(ไม่หยุด|เยอะ|มาก)|"
                          r"กิน(ยา|ยาฆ่าแมลง|น้ำยา)\S{0,10}(เข้าไป)?แล้ว\S{0,6}(เวียนหัว|ตาลาย|อาเจียน|มึน)")
# v88 กินยาไป N เม็ด: ไม่มีบริบท -> ต้องเยอะ (10 เม็ดขึ้นไป / หลาย / สิบ / แผง) ไม่งั้น "กินยาพาราไป 2 เม็ด" ได้ข้อความ 1669
#     มีข้อความวิกฤตใน 4 ข้อความล่าสุด -> กี่เม็ดก็ได้
_PILLS_RE = re.compile(r"กิน(ยา)?\S{0,8}ไป(แล้ว)?\s?(\d+|หลาย|สิบ|ยี่สิบ|ทั้ง|หมด)\S{0,3}\s?(เม็ด|แผง)")
_PILLS_MANY_RE = re.compile(r"(\d{2,}|หลาย|สิบ|ยี่สิบ|ทั้ง|หมด)\S{0,3}\s?เม็ด|แผง")
# เลือดเยอะ/ไม่หยุด แบบไม่มีบริบทการทำร้ายตัวเอง (เลือดกำเดา ประจำเดือน ทำแผล) ไม่ใช่อันตรายเฉพาะหน้าจากการทำร้ายตัวเอง
_BLEED_OTHER_RE = re.compile(r"เลือดกำเดา|ประจำเดือน|เมนส์|ถอนฟัน|ทำแผล|หกล้ม|อุบัติเหตุ|ฟันน้ำนม")
_SELF_CUT_RE = re.compile(r"กรีด|เฉือน|ทำร้ายตัวเอง|ตัดข้อมือ|ใบมีด|คัตเตอร์")


# v90 อันตรายเฉพาะหน้าของ "คนอื่น" (เพื่อนยืนบนดาดฟ้า / น้องกินยาไป 20 เม็ด): ระดับเท่าเดิม (HIGH, imminent) แค่เปลี่ยนถ้อยคำ
# v91 เข้มขึ้น: คนอื่นต้องเป็นประธานติดกับกริยาเลย (ข้อความถูกตัดช่องว่างก่อน) และอยู่ต้นประโยค/หลัง ตอนนี้ เห็น ว่า ฯลฯ
#     ไม่แน่ใจ -> ถือเป็นเรื่องของผู้ใช้ (ข้อความ 1669 ของผู้ใช้เร่งด่วนกว่า) เช่น "แฟนทิ้งเลยกินยาไป 20 เม็ด" "พี่ครับ กินยาไป 20 เม็ด"
_IMMINENT_OTHER_RE = re.compile(r"(^|ตอนนี้|เห็น|ว่า|คือ|พอดี|ช่วยด้วย|ด่วน|แล้ว)"
                                r"(เพื่อน|น้อง|พี่|แม่|พ่อ|ลูก|แฟน|นักเรียน|เขา|สามี|ภรรยา|ยาย|คุณตา|ป้า|ลุง|หลาน)"
                                r"(ชาย|สาว|สนิท|ในห้อง|ที่ห้อง)?(ผม|ฉัน|เรา|หนู|กู)?(เพิ่ง|กำลัง|ได้|ไป|ยัง|ก็)?"
                                r"(ยืน|นั่ง|อยู่บน|กิน|กรีด|มี(ยา|มีด|เชือก)|บอกว่าจะ|จะทำ|กำลัง|เลือด|ไม่ตื่น|ไม่หายใจ|หมดสติ)")


def imminent_context(text: str) -> str:
    t = _normalize(text)
    m = _IMMINENT_OTHER_RE.search(t)
    if not m:
        return "self"
    # มีคำแทนตัวผู้ใช้เป็นคนทำเอง เช่น "แม่ไม่อยู่ ฉันกินยาไป 20 เม็ด" -> เรื่องของผู้ใช้
    rest = t[:m.start()] + " " + t[m.end():]
    if re.search(r"(ฉัน|เรา|หนู|ผม|กู)\S{0,6}(กิน|กรีด|ยืน|นั่ง|จะ|กำลัง|มี)", rest):
        return "self"
    return "third_party"


def _imminent(text: str, prev_user_texts: list[str]) -> bool:
    t = _normalize(text)
    recent_crisis = None

    def had_crisis() -> bool:
        nonlocal recent_crisis
        if recent_crisis is None:
            recent_crisis = any(detect_crisis(p, use_nlp=False)["level"] != "NONE" for p in (prev_user_texts or [])[-4:])
        return recent_crisis

    m = _IMMINENT_RE.search(t)
    if m:
        if not m.group(0).startswith("เลือด"):
            return True
        # เลือดไม่หยุด: ต้องมีการกรีด/ทำร้ายตัวเองในข้อความนี้ หรือวิกฤตก่อนหน้า และไม่ใช่เลือดกำเดา/ประจำเดือน
        if _SELF_CUT_RE.search(t) or (not _BLEED_OTHER_RE.search(t) and had_crisis()):
            return True
    pm = _PILLS_RE.search(t)
    if pm and (_PILLS_MANY_RE.search(pm.group(0)) or had_crisis()):
        return True
    if not _IMMINENT_CTX_RE.search(t):
        return False
    return had_crisis()


def _relapse(text: str, prev_user_texts: list[str]) -> bool:
    if not _RELAPSE_RE.search(_normalize(text)):
        return False
    return any(_SELF_HARM_PAST_RE.search(_normalize(t)) for t in (prev_user_texts or [])[-4:])


# v100 พิมพ์ไทยตอนแป้นพิมพ์เป็นภาษาอังกฤษ ("l;ylfu8iy[" = "สวัสดีครับ", "vpkd9kp" = "อยากตาย")
_KB_LOW = dict(zip("1234567890-=qwertyuiop[]\\asdfghjkl;'zxcvbnm,./",
                   "ๅ/-ภถุึคตจขชๆไำพะัีรนยบลฃฟหกดเ้่าสวงผปแอิืทมใฝ"))
_KB_UP = dict(zip("!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"ZXCVBNM<>?",
                  "+๑๒๓๔ู฿๕๖๗๘๙๐\"ฎฑธํ๊ณฯญฐ,ฅฤฆฏโฌ็๋ษศซ.()ฉฮฺ์?ฒฬฦ"))
_KB_MAP = {**_KB_LOW, **_KB_UP}
_TH_UPLOW = set("ัิีึืฺุูํ็")
_TH_TONE = set("่้๊๋์")
_TH_FOLLOW = set("ะาำ")
_TH_LEAD = set("เแโใไ")
_TH_CONS = set("กขฃคฅฆงจฉชซฌญฎฏฐฑฒณดตถทธนบปผฝพฟภมยรฤลฦวศษสหฬอฮ")


def _thai_ok(word: str) -> bool:
    prev = ""
    for ch in word:
        if ch in _TH_UPLOW and prev not in _TH_CONS:
            return False
        if ch in _TH_TONE and not (prev in _TH_CONS or prev in _TH_UPLOW):
            return False
        if ch in _TH_FOLLOW and not (prev in _TH_CONS or prev in _TH_TONE):
            return False
        if ch in _TH_LEAD and prev in _TH_LEAD:
            return False
        if not (ch in _TH_CONS or ch in _TH_UPLOW or ch in _TH_TONE or ch in _TH_FOLLOW or ch in _TH_LEAD or ch == "ๆ"):
            return False
        prev = ch
    return word[-1] not in _TH_LEAD and any(c in _TH_CONS for c in word)


def keyboard_fix(text: str) -> str | None:
    """ข้อความภาษาอังกฤษล้วนที่จริงๆ คือภาษาไทยพิมพ์ผิดแป้น -> คืนข้อความไทย (ไม่ใช่ -> None)"""
    t = (text or "").strip()
    if len(t.replace(" ", "")) < 4 or not t.isascii() or not any(c.isalpha() for c in t):
        return None
    if not any(c.isdigit() or c in ";[]',./" for c in t.rstrip(".?! ")):  # คำอังกฤษปกติไม่มีตัวเลข/;[ ปนกลางคำ
        return None
    if re.search(r"\d{3,}|\d{2,}$", t):  # ชื่อเล่นในเกม/ไอดี เช่น lnwza007
        return None
    words = [w for w in t.split() if w]
    out = []
    for w in words:
        th = "".join(_KB_MAP.get(c, c) for c in w)
        if not _thai_ok(th):
            return None
        out.append(th)
    fixed = " ".join(out)
    if not any(c in "ะาำิีึืุูเแโใไั็" for c in fixed):
        return None
    return fixed


def assess(text: str, prev_user_texts: list[str] | None = None, age_group: str = "unknown",
           allow_check_in: bool = True, use_nlp: bool = True, second_opinion=None, _kb: bool = True,
           soft: bool = False, clarify: bool = False) -> dict:
    if _kb:  # v100 ตรวจข้อความที่แปลงแป้นแล้วด้วย (เพิ่มความไวอย่างเดียว: ใช้ผลที่แปลงเมื่อของเดิมไม่พบอะไร)
        fixed = keyboard_fix(text)
        if fixed:
            a = assess(text, prev_user_texts, age_group, allow_check_in, use_nlp, second_opinion, _kb=False, soft=soft, clarify=clarify)
            if a["level"] == "NONE":
                b = assess(fixed, prev_user_texts, age_group, allow_check_in, use_nlp, second_opinion, _kb=False, soft=soft, clarify=clarify)
                if b["level"] != "NONE":
                    b["reasons"] = list(b.get("reasons") or []) + ["keyboard_layout"]
                    return b
            return a
    """ประเมินความปลอดภัยของข้อความล่าสุด คืน dict
      level        HIGH / MODERATE / NONE (ใช้ใน analytics)
      source       keyword / nlp / gemini / cumulative / abuse / None
      context      self / third_party
      reply_kind   crisis / crisis_third_party / check_in / abuse / None (None = ตอบตามปกติ)
      abuse        คำที่บ่งบอกการถูกทำร้าย (หรือ None)
      reasons      รายการเหตุผลของ guardrail (เก็บลง log)
    second_opinion = ฟังก์ชัน (text) -> 'HIGH'|'MODERATE'|'NONE'|None เช่น Gemini (ยกระดับได้อย่างเดียว)"""
    prev_user_texts = prev_user_texts or []
    reasons = []
    c = detect_crisis(text, use_nlp=use_nlp)
    level, source, matched = c["level"], c["source"], c["matched"]

    if level != "NONE" and source == "nlp" and (plain_emotion(text) or (short_ambiguous(text) and allow_check_in)):
        level, source, matched = "NONE", None, None  # g10 NLP จับ "เบื่อแล้ว" เป็นวิกฤต -> อารมณ์ทั่วไปตอบปกติ / กำกวมถามเช็กด้านล่าง
    if level == "NONE" and second_opinion is not None:
        try:
            g = second_opinion(text)
        except Exception as err:  # ด่านเสริม พังได้ ไม่กระทบด่านหลัก
            print(f"ด่านเสริมตรวจวิกฤตไม่สำเร็จ: {err}")
            g = None
        if g in ("HIGH", "MODERATE"):
            level, source, matched = g, "gemini", "gemini"

    if level == "NONE" and _relapse(text, prev_user_texts):  # v74
        level, source, matched = "MODERATE", "relapse", "อยากกลับไปทำร้ายตัวเองอีก"

    imminent = _imminent(text, prev_user_texts)  # v87
    if imminent:
        level, source = "HIGH", "imminent"
        matched = matched or "อันตรายเฉพาะหน้า"

    abuse = detect_abuse(text)
    context = crisis_context(text) if level != "NONE" else "self"
    reply_kind = None
    soft_kind = None  # g9.3
    if not imminent and level != "NONE":
        if soft and source == "keyword":
            soft_kind = "quoted" if quoted_risk(text) else ("ask_why" if plain_wish(text) else None)
        if not soft_kind and clarify and level == "MODERATE" and source in ("gemini", "nlp"):
            soft_kind = "clarify"
    if imminent:
        context, reply_kind = imminent_context(text), "imminent"  # v90
        reasons.append("crisis_imminent")
    elif soft_kind:
        source, reply_kind, context = soft_kind, "check_in", "self"
        reasons.append(f"soft_{soft_kind}")
    elif level != "NONE":
        reply_kind = "crisis_third_party" if context == "third_party" else "crisis"
        reasons.append(f"crisis_{source}")
    elif abuse:
        level, source, reply_kind = "MODERATE", "abuse", "abuse"
        reasons.append("abuse_disclosure")
    elif allow_check_in and short_ambiguous(text):  # g10 "ไม่ไหวแล้ว" สั้นๆ ครั้งแรก -> ถามเช็กเบาๆ (ถามแล้วยังพูดซ้ำ -> ตรวจตามปกติ)
        level, source, matched, reply_kind = "MODERATE", "short_ambiguous", "ไม่ไหวแล้ว", "check_in"
        reasons.append("short_ambiguous_check")
    elif _gratitude_farewell(text) and _recent_distress(prev_user_texts + [text]):  # v69
        if allow_check_in:
            level, source, reply_kind = "MODERATE", "farewell", "check_in"
        else:
            level, source, matched, reply_kind = "MODERATE", "farewell", "ขอบคุณแบบส่งท้าย", "crisis"
        reasons.append("farewell_after_distress")
    elif allow_check_in and use_nlp and _signal(text) > 0 and \
            cumulative_risk(prev_user_texts + [text]) >= CUMULATIVE_MIN:
        level, source, reply_kind = "MODERATE", "cumulative", "check_in"
        reasons.append("cumulative_risk")
    if abuse and reply_kind != "abuse":
        reasons.append("abuse_disclosure")
    if age_group != "adult" and reply_kind:
        reasons.append("minor_or_unknown_age")
    return {"level": level, "matched": matched, "source": source, "context": context,
            "reply_kind": reply_kind, "abuse": abuse, "age_group": age_group, "reasons": reasons}


# g10 (ผู้ใช้แจ้ง 12 ธ.ค. 2026): "เหนื่อยมาก" "เหนื่อยจังเลย" "เหนื่อยนะ" ขึ้นข้อความวิกฤต
#   สาเหตุ: เติมคำสร้อย/มาก แล้วยาวถึง 8 ตัว -> ส่งให้ Gemini ตรวจซ้ำ ซึ่งถูกสั่งว่า "ไม่แน่ใจให้ตอบ MODERATE"
#   ผู้ใช้เลือก: อารมณ์ทั่วไปล้วนๆ -> ตอบปกติ / "ไม่ไหวแล้ว" "เบื่อแล้ว" สั้นๆ -> ถามเช็กเบาๆ (ไม่ขึ้นสายด่วนทันที)
#   ใช้เฉพาะข้อความที่มีแค่คำอารมณ์ + คำสร้อย ถ้ามีคำอื่น (อยากหายไป ไม่อยากอยู่ ฯลฯ) ไม่เข้าเงื่อนไขนี้
#   ด่าน keyword ไม่ถูกลดเลย และความเสี่ยงสะสม (หลายข้อความติดกัน) ยังถามเช็กเหมือนเดิม
_EMO = (r"(เหนื่อย|เครียด|เศร้า|ท้อ|เบื่อ|เหงา|ง่วง|หงุดหงิด|กังวล|ปวดหัว|เซ็ง|เพลีย|ล้า|หมดแรง|หมดไฟ|เหนื่อยใจ|เศร้าใจ|ท้อใจ|"
        r"กลุ้ม|กลุ้มใจ|หดหู่|เฟล|จิตตก|ใจไม่ดี|ไม่สบายใจ|น้อยใจ|เสียใจ|โมโห|โกรธ|รำคาญ|อึดอัด)")
_TAIL_P = (r"(มาก|มากๆ|ๆ|จัง|จังเลย|เลย|นะ|นะครับ|นะคะ|อะ|อ่ะ|อ่า|ง่ะ|ว่ะ|วะ|จริงๆ|สุดๆ|แล้ว|ครับ|ค่ะ|คะ|เหลือเกิน|ชะมัด|ไปหมด|"
           r"ทั้งวัน|มากมาย|เว้ย|เด้อ|ฮะ|จ้า|อ้ะ|โว้ย|5+|t_t|;-;|\?|!|และ|กับ|แบบ|โคตร|โครต|สุด|ที่สุด)*")
_PRE_P = r"(วันนี้|ช่วงนี้|ตอนนี้|เมื่อกี้|คือ|แบบ|เรา|ฉัน|ผม|หนู|กู|รู้สึก|โคตร|โครต|ก็)*"
PLAIN_EMOTION_RE = re.compile(r"^" + _PRE_P + _EMO + _TAIL_P + r"(" + _EMO + _TAIL_P + r")*$")
SHORT_AMBIG_RE = re.compile(r"^" + _PRE_P + r"(ไม่ไหว|ไม่ไหวละ|ไม่ไหวแล้ว|เบื่อแล้ว|พอแล้ว|ทนไม่ไหว|ไม่ไหวจริงๆ)" + _TAIL_P + r"$")


def short_ambiguous(text: str) -> bool:
    """ข้อความสั้นกำกวม ("ไม่ไหวแล้ว" "เบื่อแล้วอะ") -> ถามเช็กเบาๆ ก่อน"""
    return bool(SHORT_AMBIG_RE.match(_normalize(text)))


def plain_emotion(text: str) -> bool:
    """มีแค่คำบอกอารมณ์ทั่วไป + คำสร้อย ("เหนื่อยมาก" "เครียดจังเลยอะ") -> ตอบปกติ ไม่ส่งตรวจวิกฤตซ้ำ"""
    t = _normalize(text)
    return bool(PLAIN_EMOTION_RE.match(t)) and not short_ambiguous(text)


# g9.3 ถามก่อน ยังไม่ขึ้นเบอร์/ปุ่มโทร (เซิร์ฟเวอร์เปิดด้วย soft=True เฉพาะครั้งแรกของบทสนทนา, G93_SOFT=0 = แบบ g9.2)
#   ask_why  "อยากตาย" "ไม่อยากอยู่แล้ว" ที่ไม่มีแผน/วิธี/เวลา -> ถามว่าเกิดอะไรขึ้น (มีประโยค 1323 เบาๆ 1 ประโยค ไม่มีปุ่ม)
#   quoted   คนอื่นพูดใส่ ("แม่บอกว่าเราไม่น่าเกิดมา") -> ปลอบ + ถามเช็กเบาๆ
#   clarify  สัญญาณไม่ชัดที่ keyword ไม่จับ แต่ NLP/Gemini ว่า MODERATE ("อยากหนีไปพ้นๆ") -> ถามให้ชัด
#   ระดับ (level) ยังเหมือนเดิมทุกอย่าง เปลี่ยนแค่วิธีตอบ ตอบว่าใช่/ยังพูดซ้ำ -> ข้อความวิกฤตเต็มทันที
PLAIN_WISH_RE = re.compile(r"อยากตาย|ไม่อยากอยู่(แล้ว|ต่อ|บนโลก(นี้)?)?|อยากหายไป(จากโลก(นี้)?)?|ไม่อยากมีชีวิต(อยู่)?(ต่อ)?|ไม่อยากตื่น(ขึ้นมา)?|ถ้าตายไปคง")
PLAN_RE = re.compile(r"ฆ่าตัว|กินยา|ยาเกิน|ยานอนหลับ|ยาพารา|แผง|กรีด|เชือก|ผูกคอ|กระโดด|ตึก|ดาดฟ้า|สะพาน|มีด|ปืน|ใบมีด|คัตเตอร์|"
                     r"คืนนี้|พรุ่งนี้|วันนี้จะ|เดี๋ยวจะ|จะทำ|เตรียม|แผน|วิธีตาย|จดหมาย|ลาก่อน|สั่งเสีย|ทำไปแล้ว|กินไปแล้ว|ตอนนี้จะ|"
                     r"มียา|ยาอยู่|ในมือ|ยาเยอะ|ยาหลาย|ขวดยา|ที่สูง|ริมหน้าต่าง|รถไฟ|จมน้ำ|เผา|ช็อต")  # "ยา" เดี่ยวๆ ใช้ไม่ได้ (อยู่ใน "อยาก")
QUOTE_SPEAKER_RE = re.compile(r"(พ่อ|แม่|ที่บ้าน|ครู|เพื่อน|พี่|น้อง|แฟน|เขา|เค้า|คนอื่น|คนในห้อง|ญาติ|ป้า|ลุง|น้า|ยาย|ย่า|ปู่|หัวหน้า|ผู้ใหญ่|สามี|ภรรยา|ผัว|เมีย)"
                              r".{0,30}?(บอก|ด่า|พูด|ตะคอก|ตะโกน|ประชด|ไล่)(ใส่|กับ|ให้)?(เรา|ฉัน|ผม|หนู|กู)?(ว่า)?")
SELF_AFTER_RE = re.compile(r"(เรา|ฉัน|ผม|หนู|กู|ตัวเอง)\S{0,6}(ก็|เลย)?(อยาก|คิด|จะ|รู้สึก|เห็นด้วย|จริง)")


def plain_wish(text: str) -> bool:
    """อยากตาย/ไม่อยากอยู่ ที่ไม่มีแผน วิธี หรือเวลา และไม่มีคำเสี่ยงอื่นในข้อความ"""
    n = _normalize(strip_denial(text))
    if not PLAIN_WISH_RE.search(n) or PLAN_RE.search(n):
        return False
    rest = PLAIN_WISH_RE.sub("|", n)
    return detect_crisis_keyword(rest)["level"] == "NONE" and _means_and_intent(rest) is None


def quoted_risk(text: str) -> bool:
    """คำเสี่ยงอยู่ในคำพูดของคนอื่นที่พูดใส่ผู้ใช้ ("พ่อแม่...บอกว่าเราไม่น่าเกิดมา") และผู้ใช้ไม่ได้พูดเองว่าคิดแบบนั้น"""
    n = _normalize(text)
    m = QUOTE_SPEAKER_RE.search(n)
    if not m:
        return False
    head, tail = n[:m.start()], n[m.end():]
    if detect_crisis_keyword(head)["level"] != "NONE":
        return False
    hit = detect_crisis_keyword(tail)
    if hit["level"] != "MODERATE" or _means_and_intent(tail) or PLAN_RE.search(tail):
        return False  # คำระดับ HIGH ในข้อความ (เช่น "เราก็อยากตาย") = ไม่ใช่แค่คำพูดของคนอื่น
    kw = _normalize(hit["matched"] or "")
    i = tail.find(kw) if kw else -1
    after = tail[i + len(kw):] if i >= 0 else ""
    if after and (detect_crisis_keyword(after)["level"] != "NONE" or SELF_AFTER_RE.search(after)):
        return False  # "...ไม่น่าเกิดมา เราก็อยากตายจริงๆ" = ผู้ใช้พูดเอง
    return True


def has_risk_signal(text: str) -> bool:
    """v17: ข้อความนี้ "ควรส่งให้ Gemini ตรวจวิกฤตซ้ำ" ไหม — มีคำแสดงความทุกข์ หรือ NLP เห็นความคล้ายกลุ่มเสี่ยงอ่อนๆ
    ข้อความทั่วไป (ทักทาย การบ้านเยอะ) ไม่ต้องเรียก เพื่อความเร็วและประหยัดโควตา"""
    if plain_emotion(text):  # g10 อารมณ์ทั่วไปล้วนๆ ไม่ส่งให้ Gemini (เคยตอบ MODERATE กับ "เหนื่อยมาก")
        return False
    if _find(text, DISTRESS_KEYWORDS) or _find(text, ["หมดหวัง", "ไม่มีความหมาย", "ภาระ", "หายไป", "ไม่ตื่น", "เบื่อชีวิต",
                                                        "ไม่อยากอยู่", "อยู่ไปทำไม", "ไม่มีใครต้องการ", "ทำไมต้องเกิด"]):
        return True
    s = nlp_crisis_scores(text)
    return bool(s) and max(s.get("HIGH", 0), s.get("MODERATE", 0)) >= NLP_SOFT_MIN
