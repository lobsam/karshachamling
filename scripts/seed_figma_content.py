# ruff: noqa: E501  (long lines are article text)
"""Load the content shown in the Figma designs into a running backend, through its admin API.

    uv run python scripts/seed_figma_content.py --email you@example.org
    uv run python scripts/seed_figma_content.py --api https://api.karshachamling.org --email ...

It asks for your admin password (or reads KC_ADMIN_PASSWORD). Safe to run again: photos are
matched by their karshachamling.org address and content by its web address (slug), so a re-run
updates items instead of duplicating them. A re-run also overwrites edits made in /admin to
those items, so use --only to load just some of them:

    uv run python scripts/seed_figma_content.py --email ... --only privacy-policy --only terms-conditions

What it creates:
- photos from karshachamling.org (downloaded, then uploaded to the media library)
- Pages: home, history (About), donate (left as a draft until you add the bank details),
  privacy-policy (written for this site) and terms-conditions (copied from the current site)
- News (4), Events (4, with Tibetan lunar dates), Projects (4), Visitor guide sections (4)
"""

import argparse
import getpass
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

WP = "https://karshachamling.org/wp-content/uploads/"
USER_AGENT = "karshachamling-seed/1.0"

# key: (file on karshachamling.org, alt text)
PHOTOS = {
    "full": ("Karsha_Gompa_Full_View_Zanskar_Ladakh_Oct22_A7C_04024.jpg",
             "Karsha Gonpa on the mountainside above the Padum Valley, Zanskar."),
    "hill": ("20190727_162909-scaled.jpg", "Karsha Gonpa above the green fields of the Padum Valley."),
    "village": ("20190727_180941-scaled.jpg", "View of Karsha village from the monastery."),
    "valley": ("Karsha_Village_Padum_Valley_Zanskar_Oct22_A7C_03956.jpg",
               "Looking across the Padum Valley from Karsha village."),
    "buildings": ("Multilevel_Buildings_Karsha_Gompa_Zanskar_Oct22_A7C_03965.jpg",
                  "Buildings along the path leading up to Karsha Monastery."),
    "monk": ("Monk_Karsha_Gompa_Zanskar_Oct22_A7C_03970.jpg", "A monk at Karsha Gonpa."),
    "wheel": ("20190729_153840-1024x576.jpg", "An old prayer wheel at the monastery."),
    "study": ("20190802_155619-1024x576.jpg", "Learning at Karsha Chamling."),
    "assembly": ("IMG_5464-scaled.jpg", "A gathering in the assembly hall."),
    "walk": ("IMG_5543-scaled.jpg", "Walking through the fields of Zanskar."),
    "cham": ("IMG_5827-1024x768.jpg", "Cham dance at Karsha Monastery."),
    "lotsawa": ("Lotsawa-Pakpa-Sherab.jpg",
                "Lotsawa Phakpa Sherab. Courtesy of Stanzin Dhongag and The Treasury of Lives."),
    "nalanda": ("lanada-2.jpeg", "The Nalanda Institute of Learning under construction at Karsha Gonpa."),
    "thangka": ("thangka-1-1080x675.jpg", "A thangka painting."),
    "yak": ("Karsha_Monestry.jpg", "Karsha Monastery above the fields of Zanskar."),
}  # fmt: skip


# Legal pages. Terms are copied from the current WordPress site (karshachamling.org/terms-conditions).
# The privacy policy is written for this site: it describes what this backend and frontend collect
# (contact form, donations via Razorpay, Turnstile, Cloudflare, Google Fonts). Keep it in step with them.
PRIVACY_POLICY_BODY = """\
<p><em>Last updated on 29 November 2026</em></p>
<p>This policy explains what personal information the Karsha Chamling Monastery website (karshachamling.org) collects, why, and what we do with it. The website is run by the Summer Philosophical Symposium Culture &amp; Welfare Society (“we”, “us”), Karsha Photang, Gonpa, Zanskar Sub-Division of Kargil District, UT Ladakh 194302, India.</p>
<p>You can read the website without telling us anything about yourself. We only collect personal information when you send us a message or make a donation.</p>
<h2>When you send us a message</h2>
<p>The contact form asks for your name, email address and message. We keep these so the monastery can read and answer your message, and we email a copy to the monastery’s inbox so it can reply to you.</p>
<p>To keep out spam, the form may be checked by Cloudflare Turnstile. This sends Cloudflare a check result and your IP address; it is not used to show you advertising.</p>
<h2>When you make a donation</h2>
<p>The donation form asks for your name and email address, and optionally your phone number, PAN, address and a message. You can also choose a project to support.</p>
<ul>
<li>We use these details to record your donation, thank you, answer questions about it and issue an 80G tax receipt.</li>
<li>Your PAN, name and address are needed for 80G. We report them, with the amount, to the Income Tax Department of India as the law requires. If you do not give your PAN, you can still donate, but we cannot issue an 80G receipt.</li>
<li>Payments are handled by Razorpay. You enter your card, UPI or bank details on Razorpay’s payment window, not on our website, and we never see or store them. We share your name, email address and phone number with Razorpay so it can process the payment and send you a receipt. Razorpay’s own privacy policy applies to the payment: <a href="https://razorpay.com/privacy/">razorpay.com/privacy</a>.</li>
</ul>
<h2>Cookies</h2>
<p>Our website does not set cookies for visitors and does not use analytics or advertising trackers.</p>
<p>The only cookie our website sets is a sign-in cookie for the monastery’s own staff when they use the website’s admin area. It lasts up to 7 days.</p>
<p>Razorpay’s payment window and Cloudflare Turnstile may set their own cookies when you use them, to process payments and prevent fraud and spam.</p>
<h2>Other services the website uses</h2>
<ul>
<li><strong>Cloudflare</strong> hosts the website and stores its data. Like any web host, it handles your IP address and browser details when you visit, to deliver the pages and protect the site from attacks.</li>
<li><strong>Google Fonts</strong> supplies the website’s fonts. Your browser downloads them from Google, which receives your IP address.</li>
<li><strong>Razorpay</strong> processes donations (see above).</li>
<li><strong>An email service</strong> delivers copies of contact form messages to the monastery’s inbox.</li>
</ul>
<p>We do not sell your personal information or share it for marketing.</p>
<h2>How long we keep it</h2>
<p>We keep donation records for as long as Indian tax and accounting law requires. We keep contact messages for as long as we need them to answer you, and delete them when they are no longer needed.</p>
<h2>Your rights</h2>
<p>You can ask us what personal information we hold about you, and ask us to correct it or delete it. We will do so unless we must keep it by law (for example, donation records needed for tax). You can also withdraw your consent to us using your information; this does not affect what we did before.</p>
<h2>Contact</h2>
<p>For any question or request about your personal information, write to <a href="mailto:info@karshachamling.org">info@karshachamling.org</a> or to the address above.</p>
<p>If we change this policy, we will update it on this page and change the date at the top.</p>
"""

TERMS_BODY = """\
<p>Last updated on June 26th 2023</p>
<p>The Website Owner, including subsidiaries and affiliates (“Website” or “Website Owner” or “we” or “us” or “our”) provides the information contained on the website or any of the pages comprising the website (“website”) to visitors (“visitors”) (cumulatively referred to as “you” or “your” hereinafter) subject to the terms and conditions set out in these website terms and conditions, the privacy policy and any other relevant terms and conditions, policies and notices which may be applicable to a specific section or module of the website.</p>
<p>Welcome to our website. If you continue to browse and use this website you are agreeing to comply with and be bound by the following terms and conditions of use, which together with our privacy policy govern Karsha Chamling Monastery and Summer Philosophical Symposium Culture &amp; Welfare Society’s relationship with you in relation to this website.</p>
<p>The term ‘Karsha Chamling Monastery’ or ‘Summer Philosophical Symposium Culture &amp; Welfare Society’ or ‘us’ or ‘we’ refers to the owner of the website whose registered/operational office is KARSHA PHOTANG, GONPA, ZANSKAR SUB-DIVISION OF KARGIL DISTRICT, UT LADAKH. The term ‘you’ refers to the user or viewer of our website.</p>
<p><strong>The use of this website is subject to the following terms of use:</strong></p>
<ul>
<li>The content of the pages of this website is for your general information and use only. It is subject to change without notice.</li>
<li>Neither we nor any third parties provide any warranty or guarantee as to the accuracy, timeliness, performance, completeness or suitability of the information and materials found or offered on this website for any particular purpose. You acknowledge that such information and materials may contain inaccuracies or errors and we expressly exclude liability for any such inaccuracies or errors to the fullest extent permitted by law.</li>
<li>Your use of any information or materials on this website is entirely at your own risk, for which we shall not be liable. It shall be your own responsibility to ensure that any products, services or information available through this website meet your specific requirements.</li>
<li>This website contains material which is owned by or licensed to us. This material includes, but is not limited to, the design, layout, look, appearance and graphics. Reproduction is prohibited other than in accordance with the copyright notice, which forms part of these terms and conditions.</li>
<li>All trademarks reproduced in this website which are not the property of, or licensed to, the operator are acknowledged on the website.</li>
<li>Unauthorized use of this website may give rise to a claim for damages and/or be a criminal offense.</li>
<li>From time to time this website may also include links to other websites. These links are provided for your convenience to provide further information.</li>
<li>You may not create a link to this website from another website or document without our prior written consent.</li>
<li>Your use of this website and any dispute arising out of such use of the website is subject to the laws of India or other regulatory authority.</li>
</ul>
<p>We as a merchant shall be under no liability whatsoever in respect of any loss or damage arising directly or indirectly out of the decline of authorization for any Transaction, on Account of the Cardholder having exceeded the preset limit mutually agreed by us with our acquiring bank from time to time.</p>
<h2>Cancellation &amp; Refund Policy</h2>
<p>Since the website only accepts donations, no cancellation or returns or refunds are applicable.</p>
<h2>Need help?</h2>
<p>Contact us at info@karshachamling.org for questions related to any transaction executed on this website.</p>
"""


def content(img: dict[str, str]) -> dict[str, list[dict]]:
    """All items, keyed by admin collection. `img` maps photo keys to media ids ("cover")
    and image URLs ("url:<key>") for pictures inside article text."""

    def figure(key: str) -> str:
        alt = PHOTOS[key][1]
        return f'<figure><img src="{img["url:" + key]}" alt="{alt}"><figcaption>{alt}</figcaption></figure>'

    history_body = f"""
<blockquote><p>Zanskar Lotsawa, the translator, who established the monastery; Sherab Zangpo, who
initiated the three basic rituals; and Do-lde Rinchen, who spread it far and wide.</p></blockquote>
<h2>The founding</h2>
{figure("lotsawa")}
<p>Karsha Chamling was founded in 1030 by Zanskar Lotsawa Phakpa Sherab, a translator born in the
village of Mandha. After travelling to Tibet, he returned to Zanskar and founded the monastery of
Karcha Jamling.</p>
<p>Around 1443, Stod Jangsem Sherab Sangpo, a disciple of Je Tsongkhapa, introduced the three basic
monastic rituals: Varsika (the summer retreat), Pravana and Posadha.</p>
<p>Phakpa Sherab was the first abbot, Sherab Sangpo the second and Do-lde Rinchen the third.
Do-lde Rinchen’s remains rest in the silver stupa beneath the congregation hall.</p>
<h2>Study curriculum</h2>
<p>Young monks study grammar texts, Hindi, English, mathematics and science alongside Buddhist logic
and doctrine. Senior monks study the Lamrim, the graduated stages of the path to enlightenment.</p>
<p>Before 1959, monks from Ladakh would spend twenty to thirty years studying at the great
monasteries of Tibet: Sera, Gaden, Drepung and Tashi Lhunpo.</p>
{figure("study")}
<h2>Misfortunes and restorations</h2>
<p>The monastery has endured invasion, theft and fire, and each time its community has restored it.</p>
<ul>
<li><strong>1835</strong> — troops from Sindh destroyed the fort, the temple and the stupas.</li>
<li>Later, bandits stole many of the monastery’s sacred objects.</li>
<li><strong>1955</strong> — Pakistani troops burned scriptures and looted the monastery.</li>
<li><strong>1960</strong> — a fire destroyed the upper hall along with its texts and wall paintings.</li>
</ul>
{figure("buildings")}
<h2>Congregation hall and inner monuments</h2>
<p><strong>Upper assembly hall (11th century):</strong> a 10-foot statue of Avalokiteshvara and a
15-foot Maitreya, surrounded by wall paintings of the twelve deeds of the Buddha.</p>
<p><strong>Lower assembly hall (15th century):</strong> a 6-foot Sakyamuni Buddha, 111 volumes of the
Kangyur, 200 volumes of the Tengyur and a 7-foot stupa holding relics of Acharya Dodhe Rinchen.</p>
{figure("wheel")}
<h2>Recent achievements and ownership</h2>
<p>In 2017 His Holiness the 14th Dalai Lama appointed Venerable Lobsang Khedup as Lead Chanter of
Gyutod. Since 1760 the monastery has been held by the Ngari Tulku lineage.</p>
<h2>Periodic offerings and festivals</h2>
<p>The great prayer festival, Chotrul-Monlam-Chenmo, begins on the first day of the first Tibetan
month. Fasting is observed from the 6th to the 9th day, a 50-foot silk thangka is displayed on the
8th, alongside a 45-foot thangka of Je Tsongkhapa, the Yamantaka sadhana and a commemoration of
Penchen Lobsang Chozin. Mahakala is honoured on the 25th day of the second month, the Cham masked
dance is held on the 28th and 29th days of the fifth month, and the Gutor festival on the 29th day
of the twelfth month.</p>
{figure("cham")}
<p><em>Through invasions, fires and nearly a thousand years of change, Karsha Chamling remains a
living centre of Buddhist practice in the heart of Zanskar.</em></p>
"""

    pages = [
        {
            "slug": "home",
            "title": "Welcome to\nKarsha Chamling.",
            "summary": "Zanskar Valley’s biggest monastery of the Gelug tradition, rising above the "
            "Padum Valley of Zanskar, Ladakh, since the 11th century.",
            "cover_image_id": img["full"],
            "body": "<p>Karsha Chamling is the largest monastery of the Gelug tradition in the Zanskar "
            "Valley. It looks out over the Padum Valley of Ladakh, where the Doda River — rising "
            "from the Drang Drung Glacier near the Pensi La pass (4,400 m / 14,500 ft) — flows "
            "through the heart of Zanskar.</p><p>The Gelug school places great emphasis on "
            "monastic discipline and philosophical study. For nearly a thousand years the monastery "
            "has been a place of learning, ritual and community for the people of Zanskar.</p>",
            "status": "published",
        },
        {
            "slug": "history",
            "title": "History of Karsha Chamling Monastery",
            "summary": "Founded in 1030 by the translator Zanskar Lotsawa Phakpa Sherab, Karsha "
            "Chamling has kept the Buddhist teachings alive in Zanskar for nearly a thousand years.",
            "cover_image_id": img["hill"],
            "body": history_body,
            "status": "published",
        },
        {
            # Shown beside the online form on /donate. Draft until the real details are filled in.
            "slug": "donate",
            "title": "Bank transfer",
            "body": "<h3>Bank transfer (INR)</h3><p><strong>Beneficiary:</strong> Summer "
            "Philosophical Symposium Culture &amp; Welfare Society<br><strong>Bank:</strong> Jammu "
            "&amp; Kashmir Bank Ltd, Padum, Zanskar branch<br><strong>Account number:</strong> "
            "ADD HERE<br><strong>IFSC / MICR:</strong> ADD HERE</p>",
            "status": "draft",
        },
        {
            # Linked from the site footer ("Privacy Policy")
            "slug": "privacy-policy",
            "title": "Privacy Policy",
            "body": PRIVACY_POLICY_BODY,
            "status": "published",
        },
        {
            # Linked from the site footer ("Terms"). Payment gateways ask for the refund policy in it.
            "slug": "terms-conditions",
            "title": "Terms & Conditions",
            "body": TERMS_BODY,
            "status": "published",
        },
    ]

    news = [
        {
            "slug": "history-of-karsha-chamling-monastery",
            "title": "History of Karsha Chamling Monastery",
            "category": "heritage",
            "is_featured": True,
            "published_at": "2023-05-24T06:00:00Z",
            "cover_image_id": img["full"],
            "summary": "Discover the people, sacred spaces, and traditions that have shaped this "
            "Gelug monastery in the heart of Zanskar.",
            "body": "<p>From its founding in 1030 by the translator Zanskar Lotsawa Phakpa Sherab to "
            "the fires and invasions it survived, Karsha Chamling has carried the Buddhist teachings "
            'through nearly a thousand years.</p><p><a href="/history">Read the full history of the '
            "monastery →</a></p>",
        },
        {
            "slug": "tibetan-buddhism-lineages",
            "title": "Tibetan Buddhism Lineages",
            "category": "teachings",
            "published_at": "2023-02-23T06:00:00Z",
            "cover_image_id": img["thangka"],
            "summary": "An introduction to the Nyingma, Kagyu, Sakya, and Gelug traditions of "
            "Tibetan Buddhism.",
            "body": f"""
<p>Tibetan Buddhism, also known as Vajrayana Buddhism, has a rich history and diverse lineages, each
with its own unique practices, teachings, and rituals. Here is a short introduction to the four
major lineages.</p>
{figure("monk")}
<h2>Nyingma</h2>
<p>The oldest of the four main schools, founded in the 8th century by Padmasambhava, who is credited
with bringing Buddhism to Tibet. The Nyingma lineage emphasises Dzogchen, a meditation practice that
aims at enlightenment within a single lifetime.</p>
<h2>Kagyu</h2>
<p>Founded in the 11th century by Tilopa and Naropa, the Kagyu school is known for its emphasis on
meditation and on the direct transmission of teachings from teacher to student. Its best-known
branch, the Karma Kagyu, traces its lineage to Gampopa, a disciple of Milarepa.</p>
<h2>Sakya</h2>
<p>Founded in the 11th century by Khön Könchok Gyalpo, the Sakya school emphasises the study of
scripture and philosophical texts alongside meditation. It is home to the Lamdre teachings,
regarded as the highest teachings of the tradition.</p>
<h2>Gelug</h2>
<p>Founded in the 14th century by Je Tsongkhapa, the Gelug school is known for its emphasis on
monastic discipline and philosophical study. It is the tradition of His Holiness the Dalai Lama,
and the tradition of Karsha Chamling.</p>
<blockquote><p>Each lineage has its own practices and teachings, yet all share one goal: the
attainment of enlightenment for the benefit of all sentient beings.</p></blockquote>
""",
        },
        {
            "slug": "sacred-art-and-living-heritage",
            "title": "Sacred art & living heritage",
            "category": "heritage",
            "published_at": "2023-05-24T06:00:00Z",
            "cover_image_id": img["wheel"],
            "summary": "Explore the assembly halls, prayer wheels, wall paintings, and scriptures of "
            "Karsha Chamling.",
            "body": "<p>The upper assembly hall holds a 10-foot statue of Avalokiteshvara and a "
            "15-foot Maitreya, surrounded by wall paintings of the twelve deeds of the Buddha. The "
            "lower assembly hall keeps a 6-foot Sakyamuni Buddha, 111 volumes of the Kangyur and 200 "
            'volumes of the Tengyur.</p><p><a href="/history">Read the history of the monastery '
            "→</a></p>",
        },
        {
            "slug": "learning-in-the-heart-of-zanskar",
            "title": "Learning in the heart of Zanskar",
            "category": "monastery-life",
            "published_at": "2023-05-24T06:00:00Z",
            "cover_image_id": img["hill"],
            "summary": "From language and science to Buddhist philosophy, discover the monastery’s "
            "study curriculum.",
            "body": "<p>Young monks study grammar texts, Hindi, English, mathematics and science "
            "alongside Buddhist logic and doctrine. Senior monks study the Lamrim, the graduated "
            "stages of the path to enlightenment.</p><p>Before 1959, monks from Ladakh would spend "
            "twenty to thirty years studying at the great monasteries of Tibet: Sera, Gaden, Drepung "
            "and Tashi Lhunpo.</p>",
        },
    ]

    events = [
        {
            "slug": "chotrul-monlam-chenmo",
            "title": "Chotrul-Monlam-Chenmo",
            "category": "prayer",
            "lunar_month": 1,
            "lunar_day": 1,
            "summary": "The grand prayer festival begins on the first day of the lunar year.",
            "body": "<p>The great prayer festival begins on the first day of the first Tibetan month. "
            "Fasting is observed from the 6th to the 9th day, a 50-foot silk thangka is displayed on "
            "the 8th, alongside a 45-foot thangka of Je Tsongkhapa, the Yamantaka sadhana and a "
            "commemoration of Penchen Lobsang Chozin.</p>",
        },
        {
            "slug": "homage-to-six-armed-mahakala",
            "title": "Homage to Six-armed Mahakala",
            "category": "observance",
            "lunar_month": 2,
            "lunar_day": 25,
            "summary": "Monks gather in the upper congregation hall to honour the main protector.",
            "location": "Upper congregation hall, Karsha Gonpa",
        },
        {
            "slug": "cham-masked-dance",
            "title": "Cham masked dance",
            "category": "festival",
            "is_featured": True,
            "lunar_month": 5,
            "lunar_day": 28,
            "lunar_day_end": 29,
            "cover_image_id": img["cham"],
            "summary": "Monks perform masked dances portraying Dharmapala, the protective deities, "
            "in a living expression of Buddhist tradition.",
            "location": "Monastery courtyard, Karsha Gonpa",
            "body": "<p>The Cham is held on the 28th and 29th days of the fifth month of the Tibetan "
            "lunar calendar, in the courtyard of Karsha Gonpa. It is one of the high points of the "
            "monastery’s ritual year.</p><p>Please confirm the Gregorian dates with the monastery "
            "before travelling.</p>",
        },
        {
            "slug": "gutor-offering-puja",
            "title": "Gutor offering puja",
            "category": "festival",
            "lunar_month": 12,
            "lunar_day": 29,
            "summary": "An offering puja held on the 29th day of the twelfth lunar month.",
        },
    ]

    projects = [
        {
            "slug": "nalanda-institute-of-learning",
            "title": "Nalanda Institute of Learning",
            "is_featured": True,
            "cover_image_id": img["nalanda"],
            "summary": "Inspired by His Holiness the 14th Dalai Lama, a new centre of learning is "
            "rising at Karsha Gonpa. Every donation, big or small, is a step towards realizing this "
            "dream.",
            "body": "<p>The monastery is building the Nalanda Institute of Learning Center at Karsha "
            "Gonpa, inspired by His Holiness the 14th Dalai Lama. Your support helps complete it.</p>",
        },
        {
            "slug": "dorjee-zong-nunnery",
            "title": "Dorjee Zong Nunnery",
            "cover_image_id": img["buildings"],
            "summary": "Supporting the nuns of Dorjee Zong in their daily practice and study, and "
            "helping to care for and maintain their nunnery.",
        },
        {
            "slug": "summer-miga-symposium",
            "title": "Summer MIGA Symposium",
            "cover_image_id": img["assembly"],
            "summary": "Each summer the symposium brings monks, nuns and lay people together for "
            "teachings, philosophical study and debate in the spirit of the Gelug tradition.",
        },
        {
            "slug": "centre-of-studies-of-ancient-wisdom",
            "title": "Centre of Studies of Ancient Wisdom",
            "cover_image_id": img["study"],
            "summary": "A place of learning for young monks and the wider community, bringing "
            "together Buddhist philosophy with language, mathematics and science.",
        },
    ]

    guide = [
        {
            "slug": "getting-to-zanskar",
            "title": "Getting to Zanskar",
            "cover_image_id": img["valley"],
            "summary": "Karsha lies across the valley from Padum, the main town of Zanskar.",
            "body": "<p>Zanskar can be reached by road from three directions: from Kargil, from Leh "
            "and from Manali. Every route crosses high passes, so all three are open only in the "
            "summer months.</p>"
            "<h3>From Kargil</h3><p>The longest-established road follows the Suru Valley and "
            "crosses the Pensi La pass (4,400 m), near the Drang Drung Glacier, before descending "
            "to Padum.</p>"
            "<h3>From Leh</h3><p>A newer road runs south from Nimmu along the Zanskar River gorge "
            "directly to Padum, so you no longer need to go through Kargil. You can still travel "
            "west to Kargil and take the Pensi La road instead.</p>"
            "<h3>From Manali</h3><p>From Manali, go through the Atal Tunnel to Keylong and Darcha, "
            "then cross the Shinku La pass (about 5,090 m) into Zanskar and follow the Lungnak "
            "Valley down to Padum.</p>"
            "<h3>Arriving at Karsha</h3><p>From Padum it is a short drive across the valley to "
            "Karsha village, followed by a walk up the hillside to the monastery.</p><p>Mountain "
            "roads usually open in early summer and close with the first heavy snow. The Leh and "
            "Manali roads are newer, and some stretches may still be rough. Check road conditions "
            "locally before you set out.</p>",
        },
        {
            "slug": "visiting-with-respect",
            "title": "Visiting with respect",
            "cover_image_id": img["wheel"],
            "summary": "Karsha Chamling is a living monastery, home to a community of monks. A few "
            "simple customs help keep it a place of peace.",
            "body": "<ul><li><strong>Dress modestly.</strong> Cover shoulders and knees, and remove "
            "hats inside the halls.</li><li><strong>Remove your shoes</strong> before entering the "
            "assembly halls and temples.</li><li><strong>Walk clockwise</strong> around stupas, "
            "prayer wheels and temples.</li><li><strong>Ask before photographing</strong> monks, and "
            "before using a camera inside the halls.</li><li><strong>Keep voices low</strong>, "
            "especially during prayers and pujas.</li><li><strong>Treat sacred objects with "
            "care.</strong> Do not touch statues, thangkas or offerings.</li></ul>",
        },
        {
            "slug": "festivals",
            "title": "Plan around a festival",
            "cover_image_id": img["cham"],
            "summary": "Festival dates follow the Tibetan lunar calendar and change every year.",
            "body": "<p>On the 28th and 29th days of the fifth Tibetan month, monks perform sacred "
            'masked dances in the monastery courtyard. <a href="/events">See the annual calendar '
            "→</a></p>",
        },
        {
            "slug": "before-you-go",
            "title": "Before you go",
            "summary": "A few practical tips for the journey.",
            "body": "<ul><li><strong>Altitude:</strong> rest for a day or two on arrival, drink "
            "plenty of water and climb the monastery steps slowly.</li><li><strong>Weather:</strong> "
            "days can be warm and nights cold even in summer. Bring layers and sun protection.</li>"
            "<li><strong>Money and signal:</strong> carry enough cash, as banking is limited in "
            "Padum, and expect patchy mobile coverage.</li><li><strong>Leave no trace:</strong> carry "
            "your rubbish out of the valley.</li></ul>",
        },
    ]

    for item in news + events + projects + guide:
        item.setdefault("status", "published")
    return {"pages": pages, "news": news, "events": events, "projects": projects, "guide": guide}


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, ctype: str = ""):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Requested-With", "kc-admin")  # the backend's CSRF check
        req.add_header("Content-Type", ctype or "application/json")
        try:
            with self.opener.open(req, timeout=180) as r:
                text = r.read().decode()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} failed ({e.code}): {e.read().decode()[:400]}") from e
        except urllib.error.URLError as e:
            raise SystemExit(
                f"Cannot reach the API at {self.base} ({e.reason}). Is it running?"
            ) from e

    def upload(self, filename: str, data: bytes, alt: str, source_url: str) -> dict:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (("alt", alt), ("source_url", source_url)):
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            )
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
            + data
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        return self.call(
            "POST",
            "/admin/media",
            raw=b"".join(parts),
            ctype=f"multipart/form-data; boundary={boundary}",
        )


def download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--api", default="http://localhost:8787", help="backend URL (default: local)")
    p.add_argument("--email", required=True, help="an admin or editor account")
    p.add_argument(
        "--only",
        action="append",
        metavar="SLUG",
        help="load only this item (repeatable), leaving everything else as it is",
    )
    args = p.parse_args()
    password = os.environ.get("KC_ADMIN_PASSWORD") or getpass.getpass(
        f"Password for {args.email}: "
    )

    api = Api(args.api)
    api.call("POST", "/auth/login", {"email": args.email, "password": password})
    print(f"Signed in to {api.base}")

    img: dict[str, str] = {}
    for key, (filename, alt) in PHOTOS.items():
        source = WP + filename
        found = api.call("GET", f"/admin/media?source_url={urllib.request.quote(source, safe='')}")
        if found["items"]:
            media = found["items"][0]
            print(f"  photo  {filename}  (already uploaded)")
        else:
            print(f"  photo  {filename}  downloading and uploading…", flush=True)
            media = api.upload(filename, download(source), alt, source)
        img[key] = media["id"]
        img["url:" + key] = media["url"]

    for collection, items in content(img).items():
        existing = {
            it["slug"]: it for it in api.call("GET", f"/admin/{collection}?limit=200")["items"]
        }
        for item in items:
            if args.only and item["slug"] not in args.only:
                continue
            old = existing.get(item["slug"])
            if old:
                api.call("PUT", f"/admin/{collection}/{old['id']}", {**old, **item})
                print(f"  {collection:<9} {item['slug']}  (updated)")
            else:
                api.call("POST", f"/admin/{collection}", item)
                print(f"  {collection:<9} {item['slug']}  (created)")

    print("\nDone. Open the admin to review everything; the 'donate' page is a draft until you add")
    print("the real bank details and publish it.")


if __name__ == "__main__":
    sys.exit(main())
