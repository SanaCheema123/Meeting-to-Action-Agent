"""Demo team and three meetings in English, Urdu and a mix of both. Names and companies are invented."""
from datetime import date, timedelta

from . import db

TEAM = [
    ("Ayesha Malik", "ayesha@example.com", "+923001110001", ["Ayesha", "عائشہ"]),
    ("Bilal Ahmed", "bilal@example.com", "+923001110002", ["Bilal", "بلال"]),
    ("Hira Khan", "hira@example.com", "+923001110003", ["Hira", "حرا"]),
    ("Usman Raza", "usman@example.com", "+923001110004", ["Usman", "عثمان"]),
    ("Zara Qureshi", "zara@example.com", "+923001110005", ["Zara", "زارا"]),
]

MEETINGS = [
    ("Weekly product sync", 9, """[00:04] Ayesha: Good morning everyone, let's go through the launch checklist for the mobile app.
[00:15] Bilal: The payment screen is done but the Android build still crashes on older phones.
[00:31] Ayesha: Okay, we decided to delay the public launch to the 20th of January so we can fix the crash properly.
[00:46] Bilal: I will fix the Android crash and send a new build by Friday.
[01:02] Ayesha: Hira, can you update the app store screenshots before the end of next week?
[01:12] Hira: Yes, I'll do that.
[01:20] Usman: Customer support needs a short FAQ about the new payment options.
[01:31] Ayesha: Usman will write the payment FAQ by 6 January.
[01:44] Zara: Should we also run a small beta with fifty customers first?
[01:52] Ayesha: Good question, let's decide that next Monday.
[02:05] Ayesha: Final decision: we keep the price at 999 rupees for the first three months."""),
    ("Sales review (Urdu)", 6, """[00:03] عثمان: السلام علیکم، آج ہم دسمبر کی سیلز کا جائزہ لیں گے۔
[00:14] زارا: لاہور میں سیلز اچھی رہیں لیکن کراچی میں پچھلے مہینے سے کم ہوئیں۔
[00:29] عثمان: طے ہوا کہ کراچی میں جنوری میں دس فیصد رعایت کی مہم چلائیں گے۔
[00:43] زارا: میں کراچی کے بڑے گاہکوں کی فہرست جمعہ تک تیار کر دوں گی۔
[00:58] عثمان: بلال اگلے ہفتے تک نئی قیمتوں کی شیٹ بنا دے گا۔
[01:11] بلال: ٹھیک ہے، میں کر دوں گا۔
[01:20] عثمان: فیصلہ یہ بھی ہوا کہ ہر پیر کو سیلز کی رپورٹ شیئر ہوگی۔"""),
    ("Hiring and office move (mixed)", 2, """[00:05] Hira: Okay team, aaj do cheezein discuss karni hain, hiring aur office move.
[00:16] Usman: Backend developer ke liye ab tak 12 CVs aaye hain.
[00:27] Hira: Usman, aap shortlist kal tak share kar dein please.
[00:38] Usman: Theek hai, kal tak bhej dunga.
[00:49] Zara: Office move ke liye teen jagah dekhi hain, Gulberg wali sab se behtar hai.
[01:03] Hira: Tay hua ke hum Gulberg wala office le rahe hain, rent agreement next month sign hoga.
[01:17] Hira: Zara landlord se agreement ka draft 15 January tak le aayegi.
[01:29] Zara: Ji, main le aaungi.
[01:36] Bilal: Internet aur electricity ki setup ka kaun dekhega?
[01:44] Hira: Bilal, internet connection ka order next week tak place kar dena."""),
]


def build(force=False, today=None):
    db.init()
    if db.meetings() and not force:
        return False
    if force:
        with db.connect() as con:
            con.execute("DELETE FROM meetings")
            con.execute("DELETE FROM people")
    for name, email, phone, aliases in TEAM:
        db.add_person(name, email, phone, aliases)
    from .transcript import language, parse_text
    today = today or date.today()
    ids = []
    for title, days_ago, text in MEETINGS:
        segs = parse_text(text)
        ids.append(db.add_meeting(title, (today - timedelta(days=days_ago)).isoformat(), segs, "demo transcript",
                                  language(segs)))
    return ids
