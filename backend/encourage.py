"""v32 เพื่อนชวนระบาย (encourage)

ปัญหาที่พบใน v31: ตอนผู้ใช้ "ลังเล" (กลัวเป็นภาระ, คิดว่าเรื่องเล็ก, อาย, ไม่รู้จะเริ่มยังไง, ตอบสั้นๆ, ยังไม่อยากเล่า)
บอทมักทวนคำผู้ใช้แบบแปลกๆ ถามคำถามเดิมซ้ำ หรือกระโดดไปให้คำแนะนำ ทำให้ผู้ใช้ยิ่งไม่อยากเล่า

v32 เพิ่มขั้นนี้ก่อนตอบปกติ:
  1) detect()  ดูว่าข้อความล่าสุดเป็น "จังหวะ" ไหน (moment) โดยดูเฉพาะข้อความสั้นที่ยังไม่ได้เล่าเรื่อง
  2) reply()   หยิบประโยคจากคลังของจังหวะนั้น (encourage_bank.py) ไม่ซ้ำกับที่เคยพูด

หลักการโน้มน้าวแบบเพื่อน (ใช้ทั้งเขียนคลังเองและสั่ง Ollama แต่งเพิ่ม):
  - ทำให้รู้สึกปลอดภัย ไม่ตัดสิน ไม่มีคำตอบผิด
  - ลดแรงต้าน: ไม่ต้องเรียบเรียง เล่าทีละนิดก็ได้
  - ให้สิทธิ์เลือก: ผู้ใช้กำหนดเองว่าจะเล่าแค่ไหน
  - ถ้าผู้ใช้บอกว่ายังไม่อยากเล่า -> เคารพ ไม่ถามต่อ แต่เปิดประตูไว้ (ไม่ตื๊อ)
  - ไม่แตะข้อความวิกฤต: ขั้นนี้ทำงานหลังด่านวิกฤตเสมอ (v32: crisis.py ไม่ถูกแก้)

v33 ชวนเล่าลึกขึ้น (หาจุดอ่อนจากวัยรุ่นจำลอง 14 แบบ):
  - จังหวะใหม่: ไม่ไว้ใจบอท (distrust_bot), ติว่าทำเป็นเห็นใจ/เหมือนหุ่นยนต์ (fake_empathy), ไม่พอใจที่ถามเยอะ (why_ask),
    ระแวงว่าข้อความจะมีคนเห็น (privacy ตอบตามจริง ไม่สัญญาความลับ), แก้ว่าบอทเข้าใจผิด (correction)
  - deepen(): ผู้ใช้พูดกว้างๆ -> สะท้อนความรู้สึก + ชวนเล่าเรื่องที่เอ่ยถึงตรงๆ (ไม่เดาหัวข้อ), ยังไม่เสนอทางออกจนกว่าจะได้ฟังเรื่องจริง,
    ไม่ทวนข้อความยาวที่ต้องตัด, ขอบคุณกลางบทสนทนา -> ตอบรับแบบไม่ปิดบทสนทนา
  - _hold_advice(): ระบบเดิมให้คำแนะนำเองทั้งที่ผู้ใช้ไม่ได้ขอ (ข้อความกว้างๆ / ลังเล / บอกว่าแค่อยากระบาย) -> ฟังต่อแทน
  - ข้อความวิกฤตยังเป็นข้อความตายตัว (crisis.py แก้เฉพาะ "วลีปฏิเสธ" ตามที่ผู้ใช้อนุญาต ดู crisis.DENIAL_PHRASES)
"""
import re

from .encourage_bank import BANK

# ข้อความที่ยาวกว่านี้ถือว่าผู้ใช้เริ่ม "เล่าเรื่อง" แล้ว ให้ระบบตอบปกติ (สะท้อนเรื่องด้วยคำของผู้ใช้) ดีกว่า
MAX_LEN = 45
# จังหวะที่ใช้ได้แม้ข้อความจะมีชื่อเรื่องปัญหาปนอยู่ (เช่น "ยังไม่อยากเล่าเรื่องที่บ้าน")
TOPIC_OK = {"be_quiet", "bot_ack", "bot_smalltalk", "bot_wait", "respect_no", "want_cry", "just_listen", "fake_empathy", "why_ask", "distrust_bot", "correction", "privacy"}
MAX_LEN_TOPIC_OK = 60
# v32 รอบ 2: จังหวะที่ผู้ใช้มักอธิบายยาว (ขอโทษซ้ำ, บอกเหตุผลที่ไม่อยากได้คำแนะนำ) ให้ยาวได้มากกว่า
LONG_OK = {"almost_tell": 70, "just_listen": 90, "hesitate_burden": 75, "respect_no": 90, "fake_empathy": 90, "why_ask": 80, "distrust_bot": 80, "be_quiet": 90, "bot_ack": 70, "correction": 70, "privacy": 80}
# v33: "ขอบคุณนะที่บอกแบบนี้... คือเราแค่รู้สึกแปลกๆ ไม่รู้จะเริ่มยังไงดี" ยาวเกิน 45 แต่ยังเป็นการลังเล
# (ยกเว้นมีชื่อคน เช่น "ไม่รู้จะเริ่มพูดยังไง กลัวพ่อแม่ไม่เข้าใจ" = เรื่องการคุยกับคนอื่น ให้ระบบเดิมตอบ)
CANT_EXPLAIN_LONG = 75
PERSON_WORD = re.compile(r"พ่อ|แม่|ครู|เพื่อน|แฟน|พี่|น้อง|ที่บ้าน|หัวหน้า")
# จังหวะที่ใช้ได้แม้ข้อความจะดูเหมือนขอคำแนะนำ (เช่น "ไม่รู้จะเริ่มยังไงดี" มีคำว่า "ยังไงดี",
# "ไม่อยากฟังคำแนะนำ" มีคำว่า "คำแนะนำ" แต่เป็นการปฏิเสธ)
OVERRIDE_ADVICE = {"be_quiet", "bot_ack", "cant_explain", "respect_no", "just_listen", "fake_empathy", "why_ask", "distrust_bot", "correction", "privacy"}
# ถ้าผู้ใช้พูดคำนี้ ให้เลือกประโยคที่มีคำเดียวกันก่อน (ตอบให้ตรงคำที่เขาใช้)
ANCHORS = ["รำคาญ", "ภาระ", "ขอโทษ", "รบกวน", "อาย", "อ่อนแอ", "ตัดสิน", "ชินแล้ว", "ไม่เป็นไร", "เรื่องเล็ก", "ไร้สาระ", "ร้องไห้"]

# ลำดับสำคัญ: ไม่เอาคำแนะนำ > ปฏิเสธ > ร้องไห้ > ลังเลแบบต่างๆ > พร้อมเล่า > ตอบสั้น
PATTERNS = [
    # v33 (จำลองบทสนทนา: วัยรุ่นที่ประชด/ไม่ไว้ใจบอท เปิดใจน้อยที่สุดใน v32) ไว้ก่อนสุด เพราะมักพูดคำอื่นปนมาด้วย
    ("correction", [r"เดา(ผิด|มั่ว|ไม่ถูก)", r"ฟัง(เรา)?ผิด", r"(ใจดี|psynest|ไซเนส|บอท|แก|นาย)\S{0,4}เข้าใจผิด", r"เข้าใจผิดอีกแล้ว",
                    r"คุย(กับ)?(เธอ|แก|นาย|บอท|ใจดี|psynest|ไซเนส)?ไม่รู้เรื่อง", r"ไม่ใช่เรื่อง(เงิน|งาน|เรียน|เพื่อน|แฟน|โดนแกล้ง)", r"ไม่(ได้)?เกี่ยว(กัน)?(ซะ|สัก)หน่อย", r"ไม่ได้(บอก|พูด)ว่า\S{1,20}(ซะ|สัก)หน่อย", r"ไม่ได้หมายถึง", r"ไม่ใช่แบบนั้น", r"ฟังไม่รู้เรื่อง", r"(ตอบ|ถาม)อะไรไม่ตรง(คำถาม|เรื่อง|ที่พูด)?", r"ไม่ได้(พูด|บอก)(ว่า)?(เป็น)?เรื่อง(เงิน|เรียน)",
                    r"^(ก็)?บอก(แล้ว)?(ว่า)?ไม่ใช่",
                    # v34 (วัยรุ่นจำลอง 10 ข้อความ) "งานอะไรล่ะ เราไม่ได้พูดเรื่องงานซะหน่อย" "อยู่ดีๆ ก็ไปเรื่องเงินเฉย"
                    r"ไม่ได้(พูด|บอก)(ถึง)?(ว่า)?(เป็น)?เรื่อง\S{1,10}(ซะ|สัก)หน่อย", r"^(งาน|เงิน|เรียน)อะไร(ล่ะ|อะ|วะ)?", r"ไปเรื่อง\S{1,8}เฉย",
                    r"ทำไม(ตอบ|ถาม|พูด)(เรื่อง)?(เงิน|งาน|เรียน|เพื่อน|แฟน)", r"(ยังไม่ได้|ไม่ได้)(พูด|บอก)(ถึง)?เรื่อง\S{1,8}(เลย|สักคำ)",
                    r"ทึกทัก", r"เดา(มั่ว|เอาเอง)", r"(ตอบ|บอท)\S{0,4}มั่ว", r"(?<!ที่)ตอบไม่ตรง"]),
    # v34 (วัยรุ่นจำลองแบบประชด) ผู้ใช้บอกให้เงียบ -> ตอบสั้นที่สุด ไม่ถาม / ชมแบบประชดว่าดีขึ้น -> รับไว้สั้นๆ ไม่ขอโทษซ้ำ
    ("be_quiet", [r"เงียบ(ไป|ๆ)?(ดิ|สิ|ได้แล้ว|หน่อย|เหอะ|เถอะ)", r"บอกให้เงียบ", r"ไปพัก(เหอะ|เถอะ)", r"หุบปาก"]),
    ("bot_ack", [r"^(เออ|อ่อ|โอเค)\S{0,4}(ก็)?ดี(ละ|กว่า)?(ไม่|ที่|จะได้|$)", r"รู้ตัว(ก็)?ดี", r"ค่อยยังชั่ว", r"ดีกว่า(พวก)?(บอท|ai|เอไอ)", r"ไม่(น่ารำคาญ|บื้อ)เท่า"]),
    ("fake_empathy", [r"ก๊อปคำพูด", r"พิมพ์ซ้ำ", r"บั๊ก", r"กาก", r"นกแก้ว", r"เทปพัง", r"ทรงเดิม",r"ทำเป็น(เข้าใจ|เห็นใจ|เห็นอกเห็นใจ|ห่วง|คนดี|รู้ดี)", r"(ตอบ|พูด)(เหมือน)?(หุ่นยนต์|บอท)", r"เหมือนหุ่นยนต์",
                      r"(ตอบ|พูด|ถาม)(อะไร)?(ซ้ำ|เหมือนเดิม|วนไปวนมา)", r"ตอบวน", r"ก๊อป(ปี้)?(วาง)?มา|เลิกก๊อป|ก๊อปวาง", r"คู่มือ", r"พูดเหมือนท่องมา",
                      r"^น่ารำคาญ", r"(แก|บอท|นาย|ถาม|ตอบ|พูด)\S{0,15}น่ารำคาญ", r"รำคาญ(แก|บอท|นาย|ว่ะ)", r"รำคาญที่(เดา|ถาม|ตอบ|พูด)", r"^(ก็)?รำคาญ(อะ|อ่ะ|ว่ะ|จัง|มาก|นะ)*$", r"(ขยัน|ชอบ)เสนอ", r"เสนอ(เก่ง|อยู่นั่น)", r"(ใน|ตาม)ตำรา|ครูแนะแนว|นักจิตวิทยา|สคริปต์"]),
    ("why_ask", [r"ถาม(อะไร)?(เก่ง|เยอะ|มาก|บ่อย|นักหนา)(จัง|จริง|ไป|เกิน)?", r"ถามอีก(ละ|แล้ว)", r"เขียนเรียงความ",
                 r"เซ้าซี้", r"ถาม(แบบนี้)?อีกที", r"อย่า(มา)?ถาม", r"เลิกถาม", r"ไม่ต้อง(มา)?ถาม", r"จะเอาไป(ทำ)?(อะไร|ไร)", r"ถามทำไม", r"สอบสวน", r"นักสืบ",
                 r"คายความลับ"]),
    # v33 ระแวงว่าข้อความจะมีคนเห็น -> ตอบตามจริงว่าข้อความถูกเก็บในระบบ ไม่สัญญาว่าเป็นความลับ แนะนำไม่ต้องใส่ชื่อจริง
    ("privacy", [r"เก็บข้อมูล", r"เก็บไว้(ที่)?ไหน", r"(เอาไป)?บอกใคร(ป่ะ|ไหม|มั้ย|หรือเปล่า|รึเปล่า)", r"ใคร(จะ)?(เห็น|อ่าน)(?!ใจ)(บ้าง|ได้|ไหม|มั้ย|ป่ะ)",
                 r"(ข้อมูล|แชท|ข้อความ)(จะ)?(หลุด|รั่ว)", r"จะเอาข้อมูล", r"หลุด(ไป)?(ถึง)?(หู)?ใคร", r"ถึงหูใคร", r"ขายต่อ",
                 r"เอาไปให้(ใคร|คนอื่น)(ดู|อ่าน)?", r"ให้คนอื่น(ดู|อ่าน)", r"ห้าม(ไป)?บอกใคร", r"อย่า(ไป)?บอกใคร",
                 # v34 "มันจะปลอดภัยจริงๆ ใช่ป่ะ" "ถูกบันทึกไว้ตลอดเลยป่ะ" "ลบได้มั้ย" "จะเอาเรื่องเราไปฟ้องเหรอ"
                 r"ปลอดภัย(จริง)?ๆ?(ใช่)?(ป่ะ|ไหม|มั้ย|หรือเปล่า)", r"ถูกบันทึก", r"บันทึกไว้(ตลอด)?", r"ลบ(ได้|แชท|ข้อความ|ทิ้ง)",
                 r"เอาเรื่อง(เรา)?ไป(ฟ้อง|บอก)", r"ไปฟ้อง(ใคร)?(ป่ะ|ไหม|มั้ย|เหรอ)",
                 r"(มี)?คน(มา)?(นั่ง)?อ่านแชท", r"ข้อมูล(เรา)?(จะ)?ไปอยู่(ที่)?(ใคร|ไหน)", r"มีคนเห็น(จริง)?"]),
    ("distrust_bot", [r"บอท(จะ)?(มา)?(เข้าใจ|รู้)(อะไร|ไร|หรอ|เหรอ)", r"(คุย|เล่า)(กับ|ให้)บอท(ไป)?(ก็|ฟัง)", r"(เป็น|ก็)?แค่บอท",
                      r"ไม่ใช่คน(จริง)?", r"(หุ่นยนต์|ai|เอไอ)(จะ)?(เข้าใจ|รู้)", r"เข้าใจจริงเหรอ", r"จะไปเข้าใจ", r"(แก|นาย|บอท)เป็นใคร"]),
    ("correction", [r"^(ก็|เอ่อ|อ่า)?ไม่ใช่(?!(เรื่อง|แบบ)?(ใหญ่|เล็ก|สำคัญ|ร้ายแรง|อะไร))(เรื่อง|แบบ)?\S{0,14}(สักหน่อย|ซะหน่อย|หรอก|นะ|อะ|อ่ะ|ป่ะ)*$", r"เข้าใจผิด(แล้ว)?(อะ|นะ)?$",
                    r"ไม่ได้หมายถึง(แบบ|เรื่อง)?(นั้น|นี้)"]),
    # v32 (พบจากการจำลองบทสนทนาด้วย Ollama): "ไม่อยากฟังคำแนะนำ แค่อยากระบาย" เดิมโดนจับเป็นขอคำแนะนำเพราะมีคำว่า "แนะนำ"
    # รอบ 2 (จำลองบทสนทนา): ผู้ใช้พูดยาวและหลายแบบ เช่น "ยังไม่อยากคิดหาทางออกอะ ขอแค่ระบายเฉยๆ ก่อนได้ป่ะ"
    ("just_listen", [r"(ไม่|ไม่ได้|ยังไม่)(ค่อย)?(อยาก|ต้อง|ต้องการ).{0,22}?(แนะนำ|ทางออก|ทางแก้|วิธีแก้|แนวทาง|ช่วยคิด|ทางเลือก)",
                     r"ไม่ต้อง(รีบ)?(สอน|บอกวิธี|หาทางออก|เสนอ)", r"ไม่ได้ขอให้(ช่วย|แนะนำ)", r"(ขอ)?แค่(อยาก)?(หาที่|หาคน)?(ระบาย|มีคนฟัง|มีคนคุยด้วย|มีใครคุยด้วย|ให้(ใคร|มีคน)?ฟัง|บ่น)",
                     r"(ไม่ได้)?อยากให้(ใคร)?มาสั่ง", r"ไม่ต้องมาสั่ง",
                     r"ข้ามไป(เรื่อง)?(วิธีแก้|ทางออก|ทางแก้)", r"ยังไม่ทันเล่า", r"รีบ(แก้ปัญหา|หาทางออก)"]),
    ("respect_no", [r"(ยัง)?ไม่(ค่อย)?อยาก(เล่า|พูด|บอก)", r"ยังไม่พร้อม", r"ขอไม่เล่า", r"ไม่อยากคุยเรื่องนี้", r"ไม่อยากพูดถึง",
                    r"ไว้ก่อน(นะ|ละ|แล้วกัน)?$", r"ข้ามไปก่อน", r"ขอเก็บไว้ก่อน", r"ไม่เล่าดีกว่า", r"ขออยู่เฉยๆ",
                    r"ยังไม่อยากคิดอะไร", r"ไม่มีอะไร(จะ)?(เล่า|พูด)(แล้ว)?$"]),
    ("want_cry", [r"อยากร้องไห้", r"(กำลัง)?ร้องไห้อยู่", r"น้ำตา(จะ)?ไหล", r"น้ำตาซึม", r"กลั้นน้ำตา", r"ร้องไห้ไม่หยุด"]),
    ("hesitate_burden", [r"เป็นภาระ", r"(กลัว|เดี๋ยว|จะ)\S{0,12}รำคาญ", r"รำคาญ(เรา|ไหม|มั้ย|ป่ะ|หรือเปล่า|รึเปล่า)", r"^ขอโทษ(นะ|น้า)?(ที่)?(มีเรื่อง)?(อยาก)?(บ่น|ระบาย|เล่า|กวน|รบกวน)",
                         r"(ไม่ได้|ไม่)อยาก(กวน|รบกวน)", r"กวนเวลา", r"ถ้า(ไม่ว่าง|ยุ่งอยู่)", r"ทำให้(ลำบาก|เดือดร้อน)", r"เล่า(เยอะ|ยาว|มาก)(ไป|เกิน)", r"บ่น(เยอะ|มาก)(ไป|เกิน)", r"ขอโทษที่(บ่น|เล่า|ระบาย|มาบ่น)", r"ขอโทษ(นะ)?ที่(พูด|ถาม)(เรื่อง)?(แบบนี้|อะไร)",
                         r"พูดมากไป", r"ไม่อยากรบกวน", r"รบกวน(นาย|เธอ|คุณ)?(หรือเปล่า|ไหม|มั้ย|ป่ะ)"]),
    ("hesitate_small", [r"เรื่องเล็ก", r"ไร้สาระ", r"ไม่ได้สำคัญ", r"เรื่องนิดเดียว", r"เรื่องไม่เป็นเรื่อง", r"ดราม่าเกิน",
                        r"คิดมากไปเอง", r"ไม่น่าเครียด", r"ไม่ใช่เรื่องใหญ่"]),
    ("hesitate_shame", [r"^(ก็|แบบ)?อาย(จัง|อะ|มาก|นะ|ๆ|อ่ะ)*$", r"อายที่จะ(เล่า|พูด|บอก)", r"กลัวโดน(ตัดสิน|มองว่า|หัวเราะ|ล้อ)", r"กลัว(นาย|เธอ|คุณ)?คิดว่า", r"กลัว.*อ่อนแอ", r"ดูอ่อนแอ", r"น่าอาย",
                        r"ไม่กล้า(เล่า|พูด|บอก)",
                        r"(จะ)?ไม่โดน(ด่า|ตัดสิน|ว่า)", r"ไม่(รีบ)?ตัดสิน(ใช่|จริง|เรา)", r"โดน(ด่า|ขำ|หัวเราะ|ล้อ)(ป่ะ|ไหม|มั้ย)"]),
    # v34 (ผู้ตรวจ Ollama) ผู้ใช้ถามบอทกลับแบบคุยเล่น "แล้วนี่ทำไรอยู่เหรอ" -> ตอบสั้นๆ ตามจริงว่าเป็นบอทที่รอคุย แล้วถามกลับ
    ("bot_wait", [r"(จะ)?รอ(ได้)?นาน(แค่ไหน|เท่าไหร่|ขนาดไหน)", r"รอ(เรา)?ได้(จริง|ตลอด)(เหรอ|หรอ|ป่ะ|ไหม)"]),
    ("bot_smalltalk", [r"^(อื้อ|อืม|แล้ว)?\.*(แล้ว)?(นี่|นาย|แก|ใจดี|psynest|ไซเนส|บอท)?(ทำ(อะไร|ไร)อยู่|กินข้าว(ยัง|รึยัง)|นอน(ยัง|รึยัง))(เหรอ|หรอ|ป่ะ|อะ|ครับ|คะ)?$"]),
    # v34 เกริ่นว่ามีเรื่องหนึ่งแต่ยังลังเล -> บอกว่าอยากฟังเรื่องนั้น ให้เขาเลือกจังหวะเอง
    ("almost_tell", [r"มี(อยู่)?เรื่อง(นึง|หนึ่ง)", r"(จะ)?(เล่า|บอก)ดี(ไหม|มั้ย)", r"ไม่รู้(ว่า)?(ควร|จะ)(เล่า|บอก)(ดี)?(ไหม|มั้ย)",
                     r"ไม่แน่ใจ(ว่า)?(จะ|ควร)(เล่า|บอก)", r"มีอีกเรื่อง"]),
    ("cant_explain", [r"ไม่รู้จะ(อธิบาย|เริ่ม|เล่า|พูด|บอก)", r"(เรียบเรียง|อธิบาย|พูด|บอก)ไม่ถูก", r"ไม่รู้จะเริ่มตรงไหน",
                      r"มันยุ่งไปหมด", r"ตีกันในหัว", r"ไม่รู้ว่ารู้สึกอะไร", r"(อธิบาย|พูด|บอก)ยาก", r"เริ่ม(เล่า|พูด)(ออกมา)?ยังไง", r"(พูด|เล่า)ออกมายังไง"]),
    ("bottled_up", [r"เก็บไว้คนเดียว", r"ไม่เคย(บอก|เล่า)(ให้)?ใคร", r"อัดอั้น", r"เก็บกด", r"ไม่กล้าบอกใคร", r"เก็บมานาน",
                    r"ไม่มีใครให้(เล่า|ระบาย)"]),
    ("masking", [r"^ไม่เป็นไร(หรอก|อะ|ๆ)?$", r"ชินแล้ว", r"ช่างมัน(เถอะ)?", r"ไม่ได้เป็นอะไร(มาก)?", r"ก็โอเคมั้ง", r"ก็โอเคแหละมั้ง",
                 r"^ไม่มีอะไรหรอก$", r"ไม่เป็นไรหรอก", r"ไม่เป็นไรจริงๆ"]),
    ("ready_to_tell", [r"มีเรื่องอยาก(เล่า|ระบาย|ปรึกษา|บ่น)", r"อยาก(ระบาย|บ่น)", r"ขอ(ระบาย|บ่น)", r"อยากหาคนฟัง", r"อยากมีคนฟัง",
                       r"ฟังเราหน่อย", r"ขอเล่าหน่อย", r"อยากเล่าให้ฟัง"]),
]

# คำตอบสั้นมากที่ยังไม่ได้เล่าอะไร (นับเฉพาะคำที่อยู่ในรายการนี้ ไม่นับ "ใช่" "ไม่" ที่เป็นการตอบคำถาม)
SHORT_WORDS = {"อืม", "อือ", "อื้อ", "อืมม", "ฮืม", "อืมๆ", "ก็นั่นแหละ", "นั่นแหละ", "ไม่รู้ดิ", "ไม่รู้สิ", "ไม่รู้อะ", "ไม่รู้",
               "ก็ไม่รู้", "ไม่รู้เหมือนกัน", "ก็งั้นๆ", "งั้นๆ", "เฉยๆ", "ก็เฉยๆ", "ก็", "ก็...", "...", "..", "อะ", "เออ",
               "ก็ไม่มีอะไร", "ไม่มีอะไร", "ไม่มีไร", "ไม่มีไรหรอก", "ก็แค่นั้น", "แค่นั้นแหละ", "ไม่รู้จะพูดไร", "ไม่รู้จะพูดอะไร"}
_PARTICLE = re.compile(r"(ครับ|คับ|ค่ะ|คะ|จ้า|จ้ะ|นะ|อ่ะ|อะ|เนอะ|แหละ|ป่ะ|ปะ|อ่า|555+|[.!?…~])$")


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text.strip().lower())


def is_short_reply(text: str) -> bool:
    """ตัดคำลงท้ายออกทีละคำ แล้วเช็กทุกขั้นว่าตรงกับ SHORT_WORDS ไหม ("ก็นั่นแหละครับ" -> "ก็นั่นแหละ" ✓)"""
    t = _norm(text)
    for _ in range(4):
        if t in SHORT_WORDS:
            return True
        s = _PARTICLE.sub("", t)
        if s == t or not s:
            return False
        t = s
    return t in SHORT_WORDS


# จังหวะที่ต้องเป็น "ประโยคเกริ่นล้วนๆ" ถ้ามีเนื้อเรื่องต่อท้ายยาวกว่านี้ ให้ระบบตอบตามเรื่องนั้นแทน
LEFTOVER_CHECK = {"ready_to_tell", "masking"}
LEFTOVER_MAX = 10
LEFTOVER_FILLER = re.compile(r"อื้อ|อื้ม|อือ|อืม|เอ่อ|คือ|แบบ|เรา|จริงๆ|ล่ะ|หรอก|นิดนึง|นิดหน่อย|ขอโทษ(นะ)?|ขอบคุณ(นะ)?|\.+")
CASUAL_HINTS = ["ทักมา", "แค่ทัก", "ชม", "ดีใจ", "สนุก", "555"]
# บอทเพิ่งเสนอ "ช่วยคิดทางออก" แบบถามว่าเอาไหม แล้วผู้ใช้ตอบ "อืม" -> ยังไม่ชัดว่าตกลงหรือไม่ ให้ผู้ใช้เลือกเอง
OFFER_RE = re.compile(r"(ทางออก|แนวทาง|ทางเลือก|วิธี).*(ไหม|มั้ย|หรือ)")
AFFIRM_SHORT = {"อืม", "อือ", "อื้อ", "อืมม", "อืมๆ", "เออ"}

# "ไม่รู้จะบอกแม่ยังไง" "ไม่อยากบอกพ่อ" = เรื่องการคุยกับคนอื่น (ระบบเดิมช่วยคิดวิธีพูดได้) ไม่ใช่ลังเลจะเล่าให้บอทฟัง
OTHER_PERSON = re.compile(r"(บอก|พูดกับ|คุยกับ|เล่าให้|ขอ)(พ่อ|แม่|ครู|เพื่อน|แฟน|พี่|น้อง|เขา|ที่บ้าน|ผู้ปกครอง|ยาย|ตา|ปู่|ย่า|หัวหน้า|ใครดี)")


def detect(text: str, topic_strength: int = 0) -> str | None:
    """คืนชื่อจังหวะ (moment) หรือ None ถ้าควรให้ระบบตอบตามปกติ
    topic_strength = คะแนน keyword ของหัวข้อปัญหาที่แรงที่สุดในข้อความนี้ (ถ้าสูง แปลว่าผู้ใช้กำลังเล่าเรื่องแล้ว)"""
    t = _norm(text)
    if not t or OTHER_PERSON.search(t):
        return None
    for moment, pats in PATTERNS:
        hit = next((m for m in (re.search(p, t) for p in pats) if m), None)
        if not hit:
            continue
        limit = LONG_OK.get(moment) or (MAX_LEN_TOPIC_OK if moment in TOPIC_OK else MAX_LEN)
        if moment == "cant_explain" and not PERSON_WORD.search(t):
            limit = CANT_EXPLAIN_LONG
        if len(LEFTOVER_FILLER.sub("", t)) > limit:  # ไม่นับคำเสริม ("ขอบคุณนะ... คือเรา...") ตอนวัดความยาว
            continue
        if moment not in TOPIC_OK and topic_strength >= 12:
            continue  # มีเรื่องปัญหาชัดๆ อยู่ในข้อความ ให้ระบบเดิมสะท้อนเรื่องนั้น
        rest = t
        for p in pats:
            rest = re.sub(p, "", rest)
        rest = LEFTOVER_FILLER.sub("", rest)  # "อื้อ ไม่เป็นไรจริงๆ เราชินแล้วล่ะ" เหลือแต่คำเสริม = ยังไม่ได้เล่าเรื่อง
        if moment in LEFTOVER_CHECK and (len(_PARTICLE.sub("", rest)) > LEFTOVER_MAX or any(w in t for w in CASUAL_HINTS)):
            continue  # "มีเรื่องอยากเล่า วันนี้โดนครูชม" = เล่าเรื่องมาแล้วในข้อความเดียวกัน / ทักมาคุยเล่น
        return moment
    if is_short_reply(text):
        return "short_nudge"
    return None


def _short_streak(history: list[dict]) -> int:
    """จำนวนข้อความผู้ใช้ "ตอบสั้น" ติดกันล่าสุด (นับข้อความล่าสุดด้วย)"""
    n = 0
    for m in reversed(history):
        if m["sender"] != "user":
            continue
        if is_short_reply(m["content"]):
            n += 1
        else:
            break
    return n


def _key(s: str) -> str:
    return s[:25]


def _pick(options: list[str], used_text: str, user_text: str = "") -> str:
    """เลือกประโยคแรกที่ยังไม่เคยพูด (คลังเรียงจากดีที่สุดไว้ก่อน) ถ้าพูดครบแล้วใช้ข้อแรก
    ถ้าผู้ใช้พูดคำใน ANCHORS ให้ประโยคที่มีคำเดียวกันได้ลำดับก่อน"""
    anchors = [a for a in ANCHORS if a in user_text]
    if anchors:
        options = sorted(options, key=lambda o: not any(a in o for a in anchors))  # sorted คงลำดับเดิมในกลุ่มเดียวกัน
    for o in options:
        if _key(o) not in used_text:
            return o
    return options[0]


ADVICE_MARK = "อย่างแรก"  # คำตอบแบบให้คำแนะนำของระบบเดิมขึ้นต้นด้วยคำนี้


def _last_bot_turn(history: list[dict]) -> list[str]:
    """ข้อความของบอทในรอบก่อนหน้าข้อความล่าสุดของผู้ใช้"""
    i = len(history) - 1
    while i >= 0 and history[i]["sender"] == "user":
        i -= 1
    out = []
    while i >= 0 and history[i]["sender"] == "ai":
        out.append(history[i]["content"])
        i -= 1
    return out


def reply(history: list[dict], moment: str, used_text: str) -> list[str]:
    """ประกอบคำตอบ 1-2 กล่องสำหรับจังหวะนี้"""
    if moment == "short_nudge":
        last_user = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
        i = len(history) - 1
        while i >= 0 and history[i]["sender"] == "user":
            i -= 1
        last_bot = history[i]["content"] if i >= 0 else ""
        if _PARTICLE.sub("", _norm(last_user)) in AFFIRM_SHORT and OFFER_RE.search(last_bot):
            return [_pick(BANK["ack_choice"], used_text)]
        streak = _short_streak(history)
        if streak >= 3:
            return [_pick(BANK["stay_with"], used_text)]           # ตอบสั้นติดกันหลายครั้ง: ไม่เร่ง อยู่เป็นเพื่อนเงียบๆ
        if streak == 2:
            return [_pick(BANK["short_nudge"], used_text), _pick(BANK["feeling_menu"], used_text)]  # เสนอคำให้เลือก
        return [_pick(BANK["short_nudge"], used_text)]
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    key = moment
    if moment == "just_listen" and any(p.startswith(ADVICE_MARK) for p in _last_bot_turn(history)):
        key = "just_listen_sorry"  # เพิ่งให้คำแนะนำไปทั้งที่ผู้ใช้ไม่ได้อยากได้ -> ขอโทษก่อน
    if moment == "privacy":
        # v34 (วัยรุ่นจำลองแบบระแวง): เดิมตอบประโยคเดียวกันซ้ำทุกครั้ง -> ตอบตรงคำถาม (ลบได้ไหม / จะไปฟ้องใครไหม)
        # และถ้าเคยอธิบายแล้ว -> เสนอวิธีเล่าที่สบายใจขึ้นแทนการอธิบายซ้ำ (ข้อความทั้งหมดตรงกับหน้าขอความยินยอมของแอป)
        t = _norm(last)
        if PRIVACY_DELETE.search(t):
            key = "privacy_delete"
        elif PRIVACY_REPORT.search(t):
            key = "privacy_report"
        elif any(_key(s) in used_text for s in BANK["privacy"] + BANK["privacy_delete"] + BANK["privacy_report"]):
            return [_pick(BANK["safe_share"], used_text, last)]
    if moment == "cant_explain" and any(_key(s) in used_text for s in BANK["cant_explain"]):
        if not all(_key(s) in used_text for s in BANK["small_step"]):
            return [_pick(BANK["small_step"], used_text, last)]
        key = "cant_explain"  # v34 บอกว่าเล่าไม่ถูกซ้ำ -> เสนอก้าวเล็กๆ แทนคำเดิม
    users = [_norm(m["content"]) for m in history if m["sender"] == "user"]
    if moment in AREA_FOLLOW | {"correction"} and (QUESTION_COMPLAINT.search(_norm(last)) or no_more_questions(users)):
        # v34 (วัยรุ่นจำลอง): ผู้ใช้บ่นว่าถามเยอะ แล้วบอทขอโทษแต่ถามต่อ ("อยากให้ผมคุยแบบไหน") -> ผู้ใช้บ่นซ้ำจนจะบล็อก
        # -> ขอโทษสั้นๆ (ประโยคที่ไม่มีคำถาม) + บอกว่าจะฟังเงียบๆ ไม่ถามอะไรต่อ
        plain = [s for s in BANK[key] if not HAS_QUESTION.search(s)] or BANK["validate"]
        first = _pick(plain, used_text, last)
        said_listen = any(_key(s) in used_text for s in BANK["listen_only"])
        if _key(first) in used_text:
            return [_pick(BANK["be_quiet"] if said_listen else BANK["listen_only"], used_text)]
        return [first] if said_listen else [first, _pick(BANK["listen_only"], used_text + "\n" + first)]
    parts = [_pick(BANK[key], used_text, last)]
    if _key(parts[0]) in used_text and moment not in ("respect_no", "want_cry"):
        # v34 ประโยคในหมวดนี้พูดครบแล้ว (เคยพูดประโยคเดิม 3 รอบติด) -> รับฟังความรู้สึกแทนการพูดซ้ำ
        return [_pick(BANK["validate_unsure"] + BANK["validate"], used_text), _pick(BANK["invite_more"], used_text)]
    if moment in AREA_FOLLOW and HAS_QUESTION.search(parts[0]):
        return parts  # v33 ประโยคจาก Ollama บางประโยคถามในตัวแล้ว ("อยากให้ผมคุยแบบไหน") -> ไม่ถามซ้อนอีกกล่อง
    area = find_area(_norm(last)) if moment in AREA_FOLLOW else None
    if area:  # v33 "ก็แค่เรื่องเพื่อนอะ บอทจะมาทำเป็นเห็นใจทำไม" -> รับคำติ แล้วชวนเล่าเรื่องเพื่อนตรงๆ
        parts.append(_pick(BANK["topic_open:" + area], used_text))
        return parts
    follow = BANK.get(moment + "_follow")
    if follow:
        parts.append(_pick(follow, used_text))
    return parts


# ---------------------------------------------------------------------------
# v33 ชวนเล่าลึกขึ้น
# ---------------------------------------------------------------------------
AREA_FOLLOW = {"fake_empathy", "why_ask", "distrust_bot", "privacy"}
PRIVACY_DELETE = re.compile(r"ลบ")
PRIVACY_REPORT = re.compile(r"ฟ้อง|ไปบอก(ครู|พ่อ|แม่|ที่บ้าน|ใคร)")
HAS_QUESTION = re.compile(r"\?|ไหม|มั้ย|แบบไหน|ตรงไหน|ยังไง|อย่างไร")
DEEPEN_CATS = {"after_vent_next", "easy_choice", "welcome_continue", "validate", "validate_unsure", "low_energy"}


def is_deepen_cat(k: str) -> bool:
    return k in DEEPEN_CATS or k.startswith(("topic_open:", "reflect_feeling:", "recall_area:"))
# (ชื่อหมวดใน BANK, regex บนข้อความที่ตัดช่องว่างแล้ว) เรียงจากเจาะจงไปกว้าง
AREAS = [
    ("ที่บ้าน", r"ที่บ้าน|ในบ้าน|ครอบครัว|พ่อแม่"),
    ("ที่โรงเรียน", r"ที่โรงเรียน|ในโรงเรียน|ที่ห้อง|ในห้องเรียน"),
    ("เรื่องแฟน", r"แฟน|ความรัก|คนที่ชอบ"),
    ("เรื่องงาน", r"เรื่องงาน|ที่ทำงาน|ที่ร้าน|พาร์ทไทม์|พาร์ตไทม์|หัวหน้า"),
    ("เรื่องเรียน", r"เรื่องเรียน|การเรียน|เรื่องสอบ|การบ้าน"),
    ("เรื่องเพื่อน", r"เพื่อน"),
    ("เรื่องคน", r"เรื่องคน|คนรอบ(ข้าง|ตัว)|ผู้คน|สังคม"),
    ("เรื่องตัวเอง", r"เรื่องตัวเอง|ตัวเราเอง|เรื่องของเราเอง"),
    ("เรื่องสัตว์เลี้ยง", r"สัตว์เลี้ยง|หมาที่เลี้ยง|แมวที่เลี้ยง"),  # v34 (ผู้ตรวจ Ollama: "เรื่องเกี่ยวกับสัตว์เลี้ยงน่ะ" บอทถามเรื่องโรงเรียน)
    ("เรื่องเมื่อวาน", r"เมื่อวาน"),  # v34 "เมื่อวานมีเรื่องที่ทำให้เสียความรู้สึก" -> ถามถึงเมื่อวานตรงๆ
]
FEELINGS = [
    ("เหงา", r"เหงา|โดดเดี่ยว|ตัวคนเดียว"),
    ("น้อยใจ", r"น้อยใจ"),
    ("ผิดหวังในตัวเอง", r"ผิดหวังในตัวเอง|เฟล|โทษตัวเอง"),
    ("เสียใจ", r"เสียใจ|เศร้า|ใจหาย"),
    ("โกรธ", r"โกรธ|โมโห|หงุดหงิด|รำคาญ"),
    ("กลัว", r"กลัว|กังวล|หวั่น"),
    ("อาย", r"อาย(?!ุ)"),
    ("สับสน", r"สับสน|แปลกๆ|ตีกัน|บอกไม่ถูก"),
    ("เบื่อ", r"เบื่อ|เซ็ง"),
    ("เครียด", r"เครียด|กดดัน"),
    ("เหนื่อย", r"เหนื่อย|หมดแรง|(?:^|(?<=[^กหค])|(?<=สึก))ล้า(?![งน])|หมดพลัง"),  # v41 "ล้า" ไม่นับใน กล้า/เหล้า/คล้าย/ล้าง/ล้าน
]
_AREA_RES = [(k, re.compile(p)) for k, p in AREAS]
_FEEL_RES = [(k, re.compile(p)) for k, p in FEELINGS]


def find_area(t: str) -> str | None:
    return next((k for k, r in _AREA_RES if r.search(t)), None)


def find_feeling(t: str) -> str | None:
    return next((k for k, r in _FEEL_RES if r.search(t)), None)


# ข้อความ "กว้างๆ" = ตัดคำเสริม/คำความรู้สึก/ชื่อเรื่องออกแล้วแทบไม่เหลือเนื้อเรื่อง
VAGUE_WORDS = re.compile(r"ช่วงนี้|วันนี้|ตอนนี้|รู้สึก|มัน|ก็|แค่|เรื่อง|มีเรื่อง|นิดหน่อย|นิดนึง|เฉยๆ|ยังไงไม่รู้|ไม่รู้ทำไม|ๆ|แหละ|นั่นแหละ"
                         r"|อะ|อ่ะ|น่ะ|นะ|เลย|มาก|จัง|วุ่นวาย|หนัก|แย่|ไม่ค่อยดี|ไม่โอเค|ไม่มีอะไร|หรอก|ด้วย|ครับ|ค่ะ|คะ|บ้าง|อยู่|ทั้งวัน"
                         r"|ไม่รู้(ดิ|สิ|เหมือนกัน)?|ไม่ค่อย|ไม่มี|มี"
                         # v33 รอบ 2 (คำจากวัยรุ่นจำลอง): "ก็แค่เรื่องเดิมๆ ที่เจอทุกวันนั่นแหละ" "มันนัวๆ ไปหมด"
                         r"|ปกติ|ทั่วไป|เดิม|ทุกวัน|ชินแล้ว|ชิน|เป็นพิเศษ|เรื่อยๆ|แบบนี้|ซ้ำ|เหมือน|ต้องทำอะไร|ทำอะไร|ใครๆ|ที่เจอ|เจอ|นัว|นอยด์|หลายอย่าง|พร้อมกัน|ไปหมด|อะไร|ขนาดนั้น|ไหน")
# ข้อความกว้างๆ แบบไม่มีชื่อเรื่อง/ความรู้สึกเลย ("ก็แค่เรื่องเดิมๆ อะ") ก็ใช้ขั้นชวนเล่าลึกได้
VAGUE_GENERAL = re.compile(r"เรื่องเดิม|เรื่องทั่วไป|ทั่วๆ ?ไป|ปกติ|หลายอย่าง|ไปหมด|นัวๆ|นอยด์|เรื่องที่เจอทุกวัน|ชินแล้ว|ไม่มีอะไรเป็นพิเศษ")
DEFAULT_TAIL = "ฟังแล้วรู้สึกได้ว่ามันหนักใจอยู่นะครับ"
THANKS_TAIL = "เข้าใจมากขึ้นเลยครับ ขอบคุณที่เล่าให้ฟังนะ"
SHORT_ECHO = 25
ECHO_MAX = 62  # ข้อความผู้ใช้ (ตัดช่องว่างแล้ว) ยาวกว่านี้ ระบบเดิมจะตัดตอนทวน (บางทีตัดกลางคำ) -> เหลือแค่ท้ายประโยค
UNSAFE_HINT = re.compile(r"ไม่ปลอดภัย|ข่มขู่|ทำร้าย")
VAGUE_MAX = 6
NON_ANSWER = re.compile(r"^(ก็)?(ไม่รู้|ไม่มี|ไม่ค่อยมี|ไม่แน่ใจ|ไม่เคย)")
# กล่องที่ "ทวนคำผู้ใช้ + ท้ายประโยคกลางๆ" ของระบบเดิม (story.generic_reflect / manager)
GENERIC_TAILS = re.compile(r"(ฟังแล้วรู้สึกได้ว่ามันหนักใจอยู่นะครับ|เรื่องเงินแบบนี้หนักใจจริงๆ ครับ|มันเหงาและอึดอัดมากเลยนะครับ"
                           r"|อยู่แบบนี้คงอึดอัดและเหนื่อยใจมากนะครับ|มันค้างอยู่ในใจและเหนื่อยใจนะครับ|มันทั้งเจ็บและอึดอัดนะครับ"
                           r"|เข้าใจมากขึ้นเลยครับ ขอบคุณที่เล่าให้ฟังนะ|การรู้สึกกับตัวเองแบบนี้มันเจ็บนะครับ"
                           r"|พอไม่ได้พักก็ยิ่งเหนื่อยไปหมดเลยนะครับ|มันเจ็บและค้างอยู่ในใจมากเลยนะครับ"
                           r"|เจอแบบนี้ซ้ำๆ คงสะสมจนเหนื่อยใจมากเลยนะครับ)$")
OFFER_BUBBLE = re.compile(r"ถ้าอยากได้แนวทาง|อยากลองคิดทางออกด้วยกันไหม|ช่วยคิดทางเลือก")
# ผู้ใช้ขอความช่วยเหลือเอง -> เสนอทางออกได้ตามปกติ
ASK_HELP = re.compile(r"แนะนำ|ทางออก|ทางแก้|แนวทาง|วิธี|ช่วยคิด|ทำ(ยัง)?ไง(ดี|ได้)|จะทำไง|ควรทำ|ช่วย(หน่อย|ด้วย|ที)|ทำไงต่อ")
AREA_ONLY_MAX = 30  # v41 ข้อความที่ยาวกว่านี้เล่าเรื่องไปแล้ว ("เค้าเป็นเพื่อนสนิทสุด แต่ตอนนี้ไม่กล้าไว้ใจใคร") ไม่ต้องถามว่า "เรื่องเพื่อนเป็นยังไงบ้าง"
SUBSTANTIAL = 15  # ข้อความผู้ใช้ที่มีเนื้อเรื่อง (ไม่นับคำเสริม/คำกว้างๆ) ยาวเท่านี้ขึ้นไป = เล่าเรื่องแล้ว


def _content_len(t: str) -> int:
    return len(LEFTOVER_FILLER.sub("", t))


def _story_len(t: str) -> int:
    """ความยาวของ "เนื้อเรื่อง" (ตัดคำเสริมและคำกว้างๆ ออก) ใช้นับว่าผู้ใช้เล่าเรื่องจริงจังมาแล้วกี่ข้อความ"""
    return len(VAGUE_WORDS.sub("", LEFTOVER_FILLER.sub("", t)))


def _story_len_no_area(t: str) -> int:
    """v41 ความยาวเนื้อเรื่องที่ไม่นับชื่อเรื่อง (เพื่อน/ที่บ้าน/สัตว์เลี้ยง) = ผู้ใช้เล่าอะไรมากกว่าแค่บอกว่าเป็นเรื่องอะไร"""
    core = LEFTOVER_FILLER.sub("", t)
    for _, r in _AREA_RES:
        core = r.sub("", core)
    return len(VAGUE_WORDS.sub("", core))


def is_vague(t: str) -> bool:
    core = LEFTOVER_FILLER.sub("", t)
    for _, r in _AREA_RES + _FEEL_RES:
        core = r.sub("", core)
    return len(VAGUE_WORDS.sub("", core)) <= VAGUE_MAX


def deepen(history: list[dict], intent: str, parts: list[str], used_text: str) -> list[str]:
    """v33 ชวนเล่าลึกขึ้น (ทำหลังระบบเดิมตอบแล้ว เฉพาะคำตอบแบบ vent/clarify ที่ไม่ใช่วิกฤต)
    1) ผู้ใช้พูดกว้างๆ ("ก็เรื่องที่บ้านแหละ" "แค่เหนื่อยๆ" "ไม่รู้ดิ ไม่ค่อยมีหรอก") แล้วระบบเดิมทวนคำ + ท้ายประโยคกลางๆ
       (บางทีเดาหัวข้อผิด เช่น "ที่บ้าน" -> เรื่องเงิน) -> สะท้อนความรู้สึกที่เขาพูด + ชวนเล่าเรื่องที่เขาเอ่ยถึงตรงๆ
    2) ยังไม่ได้ฟังเรื่องจริงจัง (ข้อความยาวยังไม่ถึง 2 ข้อความ) หรือเคยเสนอไปแล้ว -> ยังไม่เสนอ "ช่วยคิดทางออก"
       เปลี่ยนเป็นถามว่าส่วนไหนค้างใจที่สุด (เว้นแต่ผู้ใช้ขอความช่วยเหลือเอง)"""
    if intent == "advice":
        return _hold_advice(history, parts, used_text)
    if intent not in ("vent", "clarify") or not parts:
        return parts
    users = [_norm(m["content"]) for m in history if m["sender"] == "user"]
    if not users:
        return parts
    t = users[-1]
    if THANKS_RE.match(t):  # v33 "อือ ขอบคุณนะใจดี" กลางบทสนทนา -> ตอบรับแบบไม่ปิดบทสนทนา (ไม่ทวนคำ ไม่ถามเรื่องใหม่)
        return [_pick(BANK["welcome_continue"], used_text)]
    if denied_topic_in(users, parts):
        return _relisten(users, used_text)  # v34 ผู้ใช้เคยบอกว่า "ไม่ใช่เรื่องเงิน" แต่ระบบเดิมยังวนกลับไปเรื่องเงิน
    bot_said = used_text + "\n" + "\n".join(parts)
    used_lines = set(used_text.split("\n"))
    generic = [i for i, p in enumerate(parts) if GENERIC_TAILS.search(p)]
    area, feel = find_area(t), find_feeling(t)
    if generic and is_vague(t) and (area or feel or NON_ANSWER.search(t) or VAGUE_GENERAL.search(t)) and not ASK_HELP.search(t):
        out = []
        if feel:
            out.append(_pick(BANK["reflect_feeling:" + feel], used_text))
        elif not area:  # ไม่มีชื่อเรื่อง/ความรู้สึก: รับฟังสั้นๆ ก่อนถาม (ไม่ใช่ถามเปล่าๆ)
            out.append(_pick(BANK["validate_unsure" if NON_ANSWER.search(t) else "validate"], used_text))
        said_now = used_text + "\n" + "\n".join(out)
        earlier = next((a for a in (find_area(u) for u in reversed(users[:-1])) if a), None)
        if area:
            out.append(_pick(BANK["topic_open:" + area], used_text))
        elif _low_energy(users) and not any(_key(s) in used_text for s in BANK["low_energy"]):
            out.append(_pick(BANK["low_energy"], said_now))  # v34 พิมพ์สั้นมากติดกัน (เหนื่อย) -> ถามแบบตอบ ใช่/ไม่ ได้
        elif earlier and not any(_key(s) in used_text for s in BANK["recall_area:" + earlier]):
            out.append(_pick(BANK["recall_area:" + earlier], said_now))  # v34 จำได้ว่าเมื่อกี้เขาเอ่ยถึงเรื่องอะไร -> ชวนกลับไปเรื่องนั้น
        elif not earlier:  # ยังไม่รู้เลยว่าเรื่องอะไร: ให้ตัวเลือกง่ายๆ (ครั้งเดียว) แล้วชวนเล่าเบาๆ
            said = "easy_choice" in _said_cats(used_text)
            out.append(_pick(BANK["invite_more" if said else "easy_choice"], said_now))
        else:
            out.append(_pick(BANK["after_vent_next"], said_now))
        return out
    if ASK_HELP.search(t):
        return parts
    if generic and area and len(users) >= 2 and _story_len_no_area(t) < AREA_ONLY_MAX and not any(_key(s) in used_text for s in BANK["topic_open:" + area]):
        # v34 ผู้ใช้เพิ่งเอ่ยชื่อเรื่อง ("มันเป็นเรื่องเกี่ยวกับสัตว์เลี้ยงน่ะ") แต่ระบบเดิมทวนคำ + ถามเรื่องอื่น -> ชวนเล่าเรื่องนั้นตรงๆ
        first = _pick(BANK["reflect_feeling:" + feel], used_text) if feel else _pick(BANK["validate"], used_text)
        return [first, _pick(BANK["topic_open:" + area], used_text + "\n" + first)]
    long_msgs = sum(1 for u in users if _story_len(u) >= SUBSTANTIAL)
    offered = bool(OFFER_BUBBLE.search(used_text))
    unsafe = any(UNSAFE_HINT.search(p) for p in parts)  # เรื่องความปลอดภัย (ถูกข่มขู่/ทำร้าย) เสนอช่วยได้ตั้งแต่แรก
    out = []
    for i, p in enumerate(parts):
        if i in generic:
            m = GENERIC_TAILS.search(p)
            if len(t) > ECHO_MAX and m.start() > 0:  # ข้อความยาวจนระบบเดิมต้องตัดตอนทวน (บางทีตัดกลางคำ) -> ไม่ทวน
                p = _pick(BANK["reflect_feeling:" + feel], used_text) if feel else p[m.start():]
            if p.endswith(THANKS_TAIL) and len(t) <= SHORT_ECHO:  # v34 ทวนคำสั้นๆ + "ขอบคุณที่เล่าให้ฟัง" ฟังเหมือนหุ่นยนต์ (ผู้ตรวจ Ollama)
                p = _pick(BANK["reflect_feeling:" + feel], used_text) if feel else _pick(BANK["validate"], used_text)
            if len(users) >= 2 and p.endswith((DEFAULT_TAIL, THANKS_TAIL)) and GENERIC_TAILS.search(p).start() > 0:
                # v34 (ผู้ตรวจ Ollama ชี้ซ้ำหลายครั้ง) รอบที่ 2 เป็นต้นไป ทวนคำผู้ใช้ทั้งประโยค + ประโยคกลางๆ = เหมือนนกแก้ว
                p = _pick(BANK["reflect_feeling:" + feel], used_text) if feel else _pick(BANK["validate"], used_text)
            if p == DEFAULT_TAIL:  # เหลือแต่ประโยคกลางๆ ประโยคเดิมทุกครั้ง -> ใช้ประโยครับฟังที่หลากหลายกว่า
                p = _pick(BANK["validate"], used_text)
        elif OFFER_BUBBLE.search(p) and not unsafe and (long_msgs < OFFER_MIN_LONG or offered):
            p = _pick(BANK["after_vent_next" if long_msgs else "invite_more"], bot_said + "\n" + "\n".join(out))  # v34 ยังไม่มีเหตุการณ์ -> ไม่ถามว่า "หลังจากนั้นเป็นยังไง"
        if p in used_lines:  # v34 ห้ามพูดประโยคเดิมซ้ำในบทสนทนาเดียว (เคยถาม "มีผู้ใหญ่ที่พอเล่าให้ฟังไหม" 3 รอบติด)
            pool = ("after_vent_next" if long_msgs else "invite_more") if HAS_QUESTION.search(p) else "validate"
            p = _pick(BANK[pool], bot_said + "\n" + "\n".join(out))
        out.append(p)
    if no_more_questions(users) and any(HAS_QUESTION.search(p) for p in out):
        return _drop_questions(out, used_text)  # v34 ผู้ใช้เพิ่งบอกว่าถามเยอะ -> รอบนี้ไม่ถาม
    return out


# v34 จำคำแก้ของผู้ใช้: "ไม่ใช่เรื่องเงิน" "ยังไม่ได้พูดเรื่องเงินสักคำ" -> ห้ามระบบเดิมพูดเรื่องนั้นอีก (เว้นแต่ผู้ใช้พูดเอง)
TOPIC_WORDS = ["เงิน", "งาน", "เรียน", "สอบ", "เพื่อน", "แฟน", "ความรัก", "ที่บ้าน", "ครอบครัว"]


def denied_topics(users: list[str]) -> set:
    out = set()
    for u in users:
        for w in TOPIC_WORDS:
            if re.search(r"(ไม่ใช่|ไม่ได้(พูด|บอก|หมายถึง|ถาม)|ยังไม่ได้(พูด|บอก))(ถึง)?(ว่า)?(เป็น)?(เรื่อง)?\S{0,6}" + w, u):
                out.add(w)
    return out


def denied_topic_in(users: list[str], parts: list[str]) -> bool:
    words = [w for w in denied_topics(users) if w not in users[-1]]
    return any(w in p for w in words for p in parts)


def _relisten(users: list[str], used_text: str) -> list[str]:
    """ตอบแบบฟังต่อโดยไม่อ้างหัวข้อที่ระบบเดา: รับฟัง + ชวนเล่าเรื่องที่ผู้ใช้เอ่ยถึงเอง (ถ้ามี)"""
    t = users[-1]
    area, feel = find_area(t), find_feeling(t)
    out = [_pick(BANK["reflect_feeling:" + feel], used_text) if feel else _pick(BANK["validate"], used_text)]
    said_now = used_text + "\n" + "\n".join(out)
    if area:
        out.append(_pick(BANK["topic_open:" + area], said_now))
    else:
        out.append(_pick(BANK["invite_more"], said_now))
    return out


REVEAL_MARK = re.compile(r"แอบร้องไห้|ไม่เคยบอก(ใคร)?|ไม่กล้าบอก(ใคร)?|กลัว(ที่บ้าน|พ่อ|แม่|ใคร|เพื่อน)\S{0,6}รู้"
                         r"|มัน(แปลก|ผิด)(ป่ะ|ไหม|มั้ย|หรือเปล่า|รึเปล่า)|เราแปลก(ไหม|มั้ย|ป่ะ)")
LOW_ENERGY_LEN = 15  # ข้อความผู้ใช้ (ตัดช่องว่างแล้ว) สั้นเท่านี้ติดกัน 2 ข้อความ + เหนื่อย/ไม่รู้ = พลังเหลือน้อย


def _low_energy(users: list[str]) -> bool:
    last2 = users[-2:]
    return len(last2) == 2 and all(len(u) <= LOW_ENERGY_LEN for u in last2) and bool(
        re.search(r"เหนื่อย|(?:^|(?<=[^กหค])|(?<=สึก))ล้า(?![งน])|หมดแรง|ง่วง|ไม่รู้|เซ็ง", " ".join(last2)))


HOLD_MOMENTS = {"be_quiet", "bot_ack", "hesitate_small", "almost_tell", "just_listen", "fake_empathy", "why_ask", "privacy", "correction", "hesitate_burden", "hesitate_shame", "cant_explain"}
OFFER_MIN_LONG = 5  # เสนอ "ช่วยคิดทางออก" ได้หลังผู้ใช้เล่าเนื้อเรื่องมาแล้วอย่างน้อยกี่ข้อความ (v34: 3 -> 5 ผู้ตรวจ Ollama ชี้ว่ายังเร็วไป)
# v34 ผู้ใช้เพิ่งบ่นว่าบอทถามเยอะ/ถามซ้ำ (ภายใน 2 ข้อความล่าสุด) -> รอบนี้ไม่ถามคำถาม ฟังอย่างเดียว
QUESTION_COMPLAINT = re.compile(r"ถาม(อะไร)?(เก่ง|เยอะ|มาก|บ่อย|นักหนา|ซ้ำ|อีก|วน)|ไม่ต้อง(มา)?ถาม|อย่า(มา)?ถาม|เลิกถาม|ถามจี้|สอบสวน|เขียนเรียงความ|เซ้าซี้")


BOT_COMPLAINT = re.compile(r"บอท|ai|เอไอ|หุ่นยนต์|สคริปต์|ก๊อป|กาก|ประสาท|บั๊ก|รำคาญ|เงียบ|นกแก้ว|ทำเป็น")


def no_more_questions(users: list[str]) -> bool:
    return any(QUESTION_COMPLAINT.search(u) for u in users[-3:-1])


def _drop_questions(parts: list[str], used_text: str) -> list[str]:
    keep = [p for p in parts if not HAS_QUESTION.search(p)]
    if not keep:
        keep = [_pick(BANK["validate"], used_text)]
    if any(_key(s) in used_text for s in BANK["listen_only"]):
        return keep  # v34 บอกไปแล้วว่าจะไม่ถาม ไม่ต้องพูดซ้ำทุกรอบ
    return keep + [_pick(BANK["listen_only"], used_text + "\n" + "\n".join(keep))]


def _hold_advice(history: list[dict], parts: list[str], used_text: str) -> list[str]:
    """v33 (วัยรุ่นจำลอง): ระบบเดิมให้คำแนะนำเป็นชุดเองหลังคุยไปหลายข้อความ แม้ผู้ใช้ไม่ได้ขอ
    เช่น ผู้ใช้พิมพ์แค่ "ก็เรื่องที่ทำงานนั่นแหละ" แล้วได้คำแนะนำเรื่องงานเอกสาร -> รู้สึกว่าบอทไม่ฟัง
    ให้คำแนะนำเฉพาะเมื่อ ผู้ใช้ขอเอง (ข้อความล่าสุด) หรือ รอบก่อนบอทเพิ่งถามว่าอยากได้แนวทางไหม (ผู้ใช้ตอบรับ)
    นอกนั้น ฟังต่อ: ชวนเล่าเรื่องที่เขาเอ่ยถึง / สะท้อนความรู้สึก / ถามส่วนที่ค้างใจ"""
    users = [_norm(m["content"]) for m in history if m["sender"] == "user"]
    if not users:
        return parts
    t = users[-1]
    # ผู้ใช้บอกว่าไม่อยากได้แนวทาง / ลังเล (ข้อความยาวเกินขั้น detect) -> ตอบตามจังหวะนั้นแทนคำแนะนำ
    moment = next((m for m, pats in PATTERNS if m in HOLD_MOMENTS and any(re.search(p, t) for p in pats)), None)
    if moment and not OTHER_PERSON.search(t) and not (moment == "cant_explain" and PERSON_WORD.search(t)):
        return reply(history, moment, used_text)
    if denied_topic_in(users, parts):  # v34 คำแนะนำเรื่องที่ผู้ใช้บอกแล้วว่า "ไม่ใช่เรื่องนี้"
        return _relisten(users, used_text)
    if len(users) >= 3 and REVEAL_MARK.search(t) and _story_len(t) >= SUBSTANTIAL and not ASK_HELP.search(t):
        # v34 ผู้ใช้เพิ่งกล้าเล่าเรื่องที่เก็บไว้ ("แอบชอบเพื่อน... ไม่รู้ว่ามันแปลกป่ะ") แต่ระบบเดิมตอบเป็นคำแนะนำ
        # -> อยู่กับเขาก่อน ขอบคุณที่กล้าเล่า แล้วให้เขาเลือกว่าอยากให้ฟังเฉยๆ หรือคิดด้วยกัน
        return [_pick(BANK["stay_after_reveal"], used_text)]
    if ASK_HELP.search(t):
        return parts
    if any(OFFER_RE.search(p) or OFFER_BUBBLE.search(p) or ADVICE_MARK in p for p in _last_bot_turn(history)):  # กำลังช่วยคิดกันอยู่แล้ว
        return parts
    if not is_vague(t):  # ผู้ใช้เล่าเรื่องชัดแล้ว (เช่น บทสนทนาชุดของผู้พัฒนา v25/v26) -> ให้ระบบเดิมช่วยคิดตามปกติ
        return parts
    area, feel = find_area(t), find_feeling(t)
    out = []
    if feel:
        out.append(_pick(BANK["reflect_feeling:" + feel], used_text))
    else:
        out.append(_pick(BANK["validate"], used_text))
    if area:
        out.append(_pick(BANK["topic_open:" + area], used_text + "\n" + "\n".join(out)))
    else:
        out.append(_pick(BANK["after_vent_next"], used_text + "\n" + "\n".join(out)))
    return out


def _said_cats(used_text: str) -> set:
    return {k for k in ("easy_choice",) if any(_key(s) in used_text for s in BANK[k])}


_ALL_LINES = None


def thank_after_hesitation(history: list[dict], intent: str, parts: list[str], used_text: str) -> list[str]:
    """ถ้ารอบก่อนบอทเพิ่งชวนเล่า (ตอบจากคลังนี้) แล้วรอบนี้ผู้ใช้ยอมเล่าเรื่อง (ระบบตอบแบบ vent/clarify)
    -> ใส่กล่องขอบคุณสั้นๆ ไว้หน้าสุด (เฉพาะถ้ายังมีที่ว่าง ไม่เกิน 3 กล่อง)"""
    global _ALL_LINES
    if _ALL_LINES is None:  # v33: ไม่นับประโยคของขั้น deepen (ไม่งั้นจะขอบคุณซ้ำทุกรอบที่ผู้ใช้เล่าต่อ)
        _ALL_LINES = {s for k, v in BANK.items() if k != "thank_resume" and not is_deepen_cat(k) for s in v}
    last = _norm(next((m["content"] for m in reversed(history) if m["sender"] == "user"), ""))
    if not any(p in _ALL_LINES for p in _last_bot_turn(history)):
        # v33: รอบก่อนบอทชวนเล่าลึก (ขั้น deepen) แล้วรอบนี้ผู้ใช้เล่าเนื้อเรื่องจริงครั้งแรก -> ขอบคุณสั้นๆ (ครั้งเดียวต่อบทสนทนา)
        deep = {s for k, v in BANK.items() if is_deepen_cat(k) and k != "welcome_continue" for s in v}
        if (intent in ("vent", "clarify") and parts and len(parts) < 3 and any(p in deep for p in _last_bot_turn(history))
                and _story_len(last) >= SUBSTANTIAL and not any(_key(s) in used_text for s in BANK["thank_resume"])):
            return [_pick(BANK["thank_resume"], used_text)] + parts
        return parts
    if THANKS_RE.match(last):  # v32 รอบ 2: "อื้อ ขอบคุณนะ" หลังบอทเคารพการปฏิเสธ -> ตอบรับเฉยๆ ไม่ทวนคำ ไม่ถามต่อ
        # v33: ใช้ประโยคที่ไม่ปิดบทสนทนาก่อน ("ทักมาได้เลย" ฟังเหมือนบอกลา ทั้งที่ผู้ใช้ยังคุยต่อ)
        return [_pick(BANK["welcome_continue"] + BANK["welcome"], used_text)]
    if any("ขอบคุณ" in p for p in parts) or QUESTION_COMPLAINT.search(last) or BOT_COMPLAINT.search(last):
        return parts  # v34 ไม่ขอบคุณซ้อน / ผู้ใช้กำลังบ่นหรือด่าบอท ไม่ใช่ "ยอมเล่า"
    if intent not in ("vent", "clarify") or not parts or len(parts) >= 3 or len(last) < THANK_MIN_LEN:
        return parts
    return [_pick(BANK["thank_resume"], used_text)] + parts


THANKS_RE = re.compile(r"^(อื้อ|อือ|อืม|อื้ม|โอเค|ok|ได้)?\.*(ก็ได้(ครับ|ค่ะ)?)?(ขอบคุณ|ขอบใจ|แต๊งกิ้ว|แต้ง)(นะ|มาก|ครับ|คับ|ค่ะ|คะ|น้า|จ้า|ๆ|อะ|\.)*(ใจดี|psynest|ไซเนส|นาย|บอท)?(ที่.{0,25})?$")
THANK_MIN_LEN = 12  # สั้นกว่านี้ยังไม่นับว่า "ยอมเล่า" (ไม่ใส่กล่องขอบคุณที่ยอมเล่า)


JUST_LISTEN_RE = re.compile("|".join(dict(PATTERNS)["just_listen"]))
NO_ADVICE_OFFER = re.compile(r"ถ้าอยากได้แนวทาง|ช่วยคิดทาง|คิดทางออก")
ASK_ADVICE = re.compile(r"แนะนำ|ทางออก|วิธี|ช่วยคิด")


def keep_listening(history: list[dict], intent: str, parts: list[str], used_text: str) -> list[str]:
    """ถ้าผู้ใช้เคยบอกในบทสนทนานี้ว่า "ไม่อยากได้คำแนะนำ" -> รอบที่ตอบแบบ vent/clarify ห้ามเสนอช่วยคิดทางออกอีก
    (เปลี่ยนกล่องนั้นเป็นประโยคชวนเล่าต่อ) เว้นแต่รอบนี้ผู้ใช้กลับมาขอคำแนะนำเอง"""
    if intent not in ("vent", "clarify") or not any(NO_ADVICE_OFFER.search(p) for p in parts):
        return parts
    users = [_norm(m["content"]) for m in history if m["sender"] == "user"]
    if not users or not any(JUST_LISTEN_RE.search(u) for u in users[:-1]):
        return parts
    if ASK_ADVICE.search(users[-1]) and not JUST_LISTEN_RE.search(users[-1]):
        return parts
    out = []
    for p in parts:
        if NO_ADVICE_OFFER.search(p):
            p = _pick(BANK["invite_more"], used_text + "\n" + "\n".join(out))
        out.append(p)
    return out


def gemini_style_examples(n: int = 8) -> str:
    """ตัวอย่างประโยคชวนระบายสำหรับใส่ใน system prompt ของ Gemini (ให้ Gemini พูดโทนเดียวกัน)"""
    picks = []
    for m in ("invite_more", "short_nudge", "hesitate_burden", "hesitate_small", "cant_explain", "respect_no", "thank_share", "masking"):
        if BANK.get(m):
            picks.append(f"- ({m}) {BANK[m][0]}")
    return "\n".join(picks[:n])
