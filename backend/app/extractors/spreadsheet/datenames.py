"""Month and day names for number formats that carry a language code, as Excel shows them."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DateNames:
    months: tuple[str, ...]
    months_short: tuple[str, ...]
    days: tuple[str, ...]
    """Sunday first, like Excel's day numbers."""
    days_short: tuple[str, ...]
    halves: tuple[str, ...] = ("AM", "PM")


def _names(months: str, months_short: str, days: str, days_short: str, halves: str = "AM|PM") -> DateNames:
    return DateNames(*(tuple(part.split("|")) for part in (months, months_short, days, days_short, halves)))


ENGLISH = _names(
    "January|February|March|April|May|June|July|August|September|October|November|December",
    "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec",
    "Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday",
    "Sun|Mon|Tue|Wed|Thu|Fri|Sat",
)

_BY_LANGUAGE = {
    0x07: _names(  # German
        "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember",
        "Jan|Feb|Mrz|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez",
        "Sonntag|Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag",
        "So|Mo|Di|Mi|Do|Fr|Sa",
    ),
    0x0C: _names(  # French
        "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre",
        "janv.|févr.|mars|avr.|mai|juin|juil.|août|sept.|oct.|nov.|déc.",
        "dimanche|lundi|mardi|mercredi|jeudi|vendredi|samedi",
        "dim.|lun.|mar.|mer.|jeu.|ven.|sam.",
    ),
    0x0A: _names(  # Spanish
        "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre",
        "ene.|feb.|mar.|abr.|may.|jun.|jul.|ago.|sep.|oct.|nov.|dic.",
        "domingo|lunes|martes|miércoles|jueves|viernes|sábado",
        "do.|lu.|ma.|mi.|ju.|vi.|sá.",
    ),
    0x10: _names(  # Italian
        "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre",
        "gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic",
        "domenica|lunedì|martedì|mercoledì|giovedì|venerdì|sabato",
        "dom|lun|mar|mer|gio|ven|sab",
    ),
    0x16: _names(  # Portuguese
        "janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro",
        "jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez",
        "domingo|segunda-feira|terça-feira|quarta-feira|quinta-feira|sexta-feira|sábado",
        "dom|seg|ter|qua|qui|sex|sáb",
    ),
    0x13: _names(  # Dutch
        "januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december",
        "jan|feb|mrt|apr|mei|jun|jul|aug|sep|okt|nov|dec",
        "zondag|maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag",
        "zo|ma|di|wo|do|vr|za",
    ),
    0x45: _names(  # Bangla
        "জানুয়ারী|ফেব্রুয়ারী|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগস্ট|সেপ্টেম্বর|অক্টোবর|নভেম্বর|ডিসেম্বর",
        "জানু.|ফেব্রু.|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগ.|সেপ্টে.|অক্টো.|নভে.|ডিসে.",
        "রবিবার|সোমবার|মঙ্গলবার|বুধবার|বৃহস্পতিবার|শুক্রবার|শনিবার",
        "রবি.|সোম.|মঙ্গল.|বুধ.|বৃহস্পতি.|শুক্র.|শনি.",
    ),
    0x01: _names(  # Arabic
        "يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغسطس|سبتمبر|أكتوبر|نوفمبر|ديسمبر",
        "يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغسطس|سبتمبر|أكتوبر|نوفمبر|ديسمبر",
        "الأحد|الإثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت",
        "الأحد|الإثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت",
        "ص|م",
    ),
    0x04: _names(  # Chinese
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "1月|2月|3月|4月|5月|6月|7月|8月|9月|10月|11月|12月",
        "星期日|星期一|星期二|星期三|星期四|星期五|星期六",
        "周日|周一|周二|周三|周四|周五|周六",
        "上午|下午",
    ),
    0x11: _names(  # Japanese
        "1月|2月|3月|4月|5月|6月|7月|8月|9月|10月|11月|12月",
        "1|2|3|4|5|6|7|8|9|10|11|12",
        "日曜日|月曜日|火曜日|水曜日|木曜日|金曜日|土曜日",
        "日|月|火|水|木|金|土",
        "午前|午後",
    ),
    0x12: _names(  # Korean
        "1월|2월|3월|4월|5월|6월|7월|8월|9월|10월|11월|12월",
        "1|2|3|4|5|6|7|8|9|10|11|12",
        "일요일|월요일|화요일|수요일|목요일|금요일|토요일",
        "일|월|화|수|목|금|토",
        "오전|오후",
    ),
    0x39: _names(  # Hindi
        "जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितम्बर|अक्तूबर|नवम्बर|दिसम्बर",
        "जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितम्बर|अक्तूबर|नवम्बर|दिसम्बर",
        "रविवार|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार",
        "रवि.|सोम.|मंगल.|बुध.|गुरु.|शुक्र.|शनि.",
        "पूर्वाह्न|अपराह्न",
    ),
    0x19: _names(  # Russian
        "Январь|Февраль|Март|Апрель|Май|Июнь|Июль|Август|Сентябрь|Октябрь|Ноябрь|Декабрь",
        "янв|фев|мар|апр|май|июн|июл|авг|сен|окт|ноя|дек",
        "воскресенье|понедельник|вторник|среда|четверг|пятница|суббота",
        "Вс|Пн|Вт|Ср|Чт|Пт|Сб",
    ),
    0x1F: _names(  # Turkish
        "Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık",
        "Oca|Şub|Mar|Nis|May|Haz|Tem|Ağu|Eyl|Eki|Kas|Ara",
        "Pazar|Pazartesi|Salı|Çarşamba|Perşembe|Cuma|Cumartesi",
        "Paz|Pzt|Sal|Çar|Per|Cum|Cmt",
        "ÖÖ|ÖS",
    ),
    0x02: _names(  # Bulgarian
        "януари|февруари|март|април|май|юни|юли|август|септември|октомври|ноември|декември",
        "яну|фев|мар|апр|май|юни|юли|авг|сеп|окт|ное|дек",
        "неделя|понеделник|вторник|сряда|четвъртък|петък|събота",
        "нед|пон|вт|ср|четв|пет|съб",
    ),
    0x05: _names(  # Czech
        "leden|únor|březen|duben|květen|červen|červenec|srpen|září|říjen|listopad|prosinec",
        "I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII",
        "neděle|pondělí|úterý|středa|čtvrtek|pátek|sobota",
        "ne|po|út|st|čt|pá|so",
        "dop.|odp.",
    ),
    0x06: _names(  # Danish
        "januar|februar|marts|april|maj|juni|juli|august|september|oktober|november|december",
        "jan|feb|mar|apr|maj|jun|jul|aug|sep|okt|nov|dec",
        "søndag|mandag|tirsdag|onsdag|torsdag|fredag|lørdag",
        "sø|ma|ti|on|to|fr|lø",
    ),
    0x08: _names(  # Greek
        "Ιανουάριος|Φεβρουάριος|Μάρτιος|Απρίλιος|Μάιος|Ιούνιος|Ιούλιος|Αύγουστος|Σεπτέμβριος|Οκτώβριος|Νοέμβριος|Δεκέμβριος",
        "Ιαν|Φεβ|Μαρ|Απρ|Μαϊ|Ιουν|Ιουλ|Αυγ|Σεπ|Οκτ|Νοε|Δεκ",
        "Κυριακή|Δευτέρα|Τρίτη|Τετάρτη|Πέμπτη|Παρασκευή|Σάββατο",
        "Κυρ|Δευ|Τρι|Τετ|Πεμ|Παρ|Σαβ",
        "πμ|μμ",
    ),
    0x0B: _names(  # Finnish
        "tammikuu|helmikuu|maaliskuu|huhtikuu|toukokuu|kesäkuu|heinäkuu|elokuu|syyskuu|lokakuu|marraskuu|joulukuu",
        "tammi|helmi|maalis|huhti|touko|kesä|heinä|elo|syys|loka|marras|joulu",
        "sunnuntai|maanantai|tiistai|keskiviikko|torstai|perjantai|lauantai",
        "su|ma|ti|ke|to|pe|la",
        "ap.|ip.",
    ),
    0x0D: _names(  # Hebrew
        "ינואר|פברואר|מרץ|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר",
        "ינו|פבר|מרץ|אפר|מאי|יונ|יול|אוג|ספט|אוק|נוב|דצמ",
        "יום ראשון|יום שני|יום שלישי|יום רביעי|יום חמישי|יום שישי|שבת",
        "יום א|יום ב|יום ג|יום ד|יום ה|יום ו|שבת",
    ),
    0x0E: _names(  # Hungarian
        "január|február|március|április|május|június|július|augusztus|szeptember|október|november|december",
        "jan.|febr.|márc.|ápr.|máj.|jún.|júl.|aug.|szept.|okt.|nov.|dec.",
        "vasárnap|hétfő|kedd|szerda|csütörtök|péntek|szombat",
        "V|H|K|Sze|Cs|P|Szo",
        "de.|du.",
    ),
    0x14: _names(  # Norwegian
        "januar|februar|mars|april|mai|juni|juli|august|september|oktober|november|desember",
        "jan|feb|mar|apr|mai|jun|jul|aug|sep|okt|nov|des",
        "søndag|mandag|tirsdag|onsdag|torsdag|fredag|lørdag",
        "søn|man|tir|ons|tor|fre|lør",
        "a.m.|p.m.",
    ),
    0x15: _names(  # Polish
        "styczeń|luty|marzec|kwiecień|maj|czerwiec|lipiec|sierpień|wrzesień|październik|listopad|grudzień",
        "sty|lut|mar|kwi|maj|cze|lip|sie|wrz|paź|lis|gru",
        "niedziela|poniedziałek|wtorek|środa|czwartek|piątek|sobota",
        "niedz.|pon.|wt.|śr.|czw.|pt.|sob.",
    ),
    0x18: _names(  # Romanian
        "ianuarie|februarie|martie|aprilie|mai|iunie|iulie|august|septembrie|octombrie|noiembrie|decembrie",
        "ian.|feb.|mar.|apr.|mai|iun.|iul.|aug.|sept.|oct.|nov.|dec.",
        "duminică|luni|marți|miercuri|joi|vineri|sâmbătă",
        "dum.|lun.|mar.|mie.|joi|vin.|sâm.",
        "a.m.|p.m.",
    ),
    0x1A: _names(  # Croatian
        "siječanj|veljača|ožujak|travanj|svibanj|lipanj|srpanj|kolovoz|rujan|listopad|studeni|prosinac",
        "sij|vlj|ožu|tra|svi|lip|srp|kol|ruj|lis|stu|pro",
        "nedjelja|ponedjeljak|utorak|srijeda|četvrtak|petak|subota",
        "ned|pon|uto|sri|čet|pet|sub",
    ),
    0x1B: _names(  # Slovak
        "január|február|marec|apríl|máj|jún|júl|august|september|október|november|december",
        "1|2|3|4|5|6|7|8|9|10|11|12",
        "nedeľa|pondelok|utorok|streda|štvrtok|piatok|sobota",
        "ne|po|ut|st|št|pi|so",
    ),
    0x1D: _names(  # Swedish
        "januari|februari|mars|april|maj|juni|juli|augusti|september|oktober|november|december",
        "jan|feb|mar|apr|maj|jun|jul|aug|sep|okt|nov|dec",
        "söndag|måndag|tisdag|onsdag|torsdag|fredag|lördag",
        "sön|mån|tis|ons|tor|fre|lör",
    ),
    0x1E: _names(  # Thai
        "มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม",
        "ม.ค.|ก.พ.|มี.ค.|เม.ย.|พ.ค.|มิ.ย.|ก.ค.|ส.ค.|ก.ย.|ต.ค.|พ.ย.|ธ.ค.",
        "อาทิตย์|จันทร์|อังคาร|พุธ|พฤหัสบดี|ศุกร์|เสาร์",
        "อา.|จ.|อ.|พ.|พฤ.|ศ.|ส.",
    ),
    0x20: _names(  # Urdu
        "جنوری|فروری|مارچ|اپریل|مئی|جون|جولائی|اگست|ستمبر|اکتوبر|نومبر|دسمبر",
        "جنوری|فروری|مارچ|اپریل|مئی|جون|جولائی|اگست|ستمبر|اکتوبر|نومبر|دسمبر",
        "اتوار|پير|منگل|بدھ|جمعرات|جمعه|هفته",
        "اتوار|پير|منگل|بدھ|جمعرات|جمعه|هفته",
    ),
    0x21: _names(  # Indonesian
        "Januari|Februari|Maret|April|Mei|Juni|Juli|Agustus|September|Oktober|November|Desember",
        "Jan|Feb|Mar|Apr|Mei|Jun|Jul|Agu|Sep|Okt|Nov|Des",
        "Minggu|Senin|Selasa|Rabu|Kamis|Jumat|Sabtu",
        "Mgg|Sen|Sel|Rab|Kam|Jum|Sab",
    ),
    0x22: _names(  # Ukrainian
        "січень|лютий|березень|квітень|травень|червень|липень|серпень|вересень|жовтень|листопад|грудень",
        "Січ|Лют|Бер|Кві|Тра|Чер|Лип|Сер|Вер|Жов|Лис|Гру",
        "неділя|понеділок|вівторок|середа|четвер|п'ятниця|субота",
        "Нд|Пн|Вт|Ср|Чт|Пт|Сб",
    ),
    0x24: _names(  # Slovenian
        "januar|februar|marec|april|maj|junij|julij|avgust|september|oktober|november|december",
        "jan.|feb.|mar.|apr.|maj|jun.|jul.|avg.|sep.|okt.|nov.|dec.",
        "nedelja|ponedeljek|torek|sreda|četrtek|petek|sobota",
        "ned.|pon.|tor.|sre.|čet.|pet.|sob.",
        "dop.|pop.",
    ),
    0x25: _names(  # Estonian
        "jaanuar|veebruar|märts|aprill|mai|juuni|juuli|august|september|oktoober|november|detsember",
        "jaan|veebr|märts|apr|mai|juuni|juuli|aug|sept|okt|nov|dets",
        "pühapäev|esmaspäev|teisipäev|kolmapäev|neljapäev|reede|laupäev",
        "P|E|T|K|N|R|L",
    ),
    0x26: _names(  # Latvian
        "janvāris|februāris|marts|aprīlis|maijs|jūnijs|jūlijs|augusts|septembris|oktobris|novembris|decembris",
        "janv.|febr.|marts|apr.|maijs|jūn.|jūl.|aug.|sept.|okt.|nov.|dec.",
        "svētdiena|pirmdiena|otrdiena|trešdiena|ceturtdiena|piektdiena|sestdiena",
        "Svētd.|Pirmd.|Otrd.|Trešd.|Ceturtd.|Piektd.|Sestd.",
        "priekšp.|pēcp.",
    ),
    0x27: _names(  # Lithuanian
        "sausis|vasaris|kovas|balandis|gegužė|birželis|liepa|rugpjūtis|rugsėjis|spalis|lapkritis|gruodis",
        "saus.|vas.|kov.|bal.|geg.|birž.|liep.|rugp.|rugs.|spal.|lapkr.|gruod.",
        "sekmadienis|pirmadienis|antradienis|trečiadienis|ketvirtadienis|penktadienis|šeštadienis",
        "sk|pr|an|tr|kt|pn|št",
        "priešpiet|popiet",
    ),
    0x29: _names(  # Persian
        "ژانويه|فوريه|مارس|آوريل|مه|ژوئن|ژوئيه|اوت|سپتامبر|اُكتبر|نوامبر|دسامبر",
        "ژانويه|فوريه|مارس|آوريل|مه|ژوئن|ژوئيه|اوت|سپتامبر|اُكتبر|نوامبر|دسامبر",
        "يكشنبه|دوشنبه|سه شنبه|چهارشنبه|پنجشنبه|جمعه|شنبه",
        "يكشنبه|دوشنبه|سه شنبه|چهارشنبه|پنجشنبه|جمعه|شنبه",
        "ق.ظ|ب.ظ",
    ),
    0x2A: _names(  # Vietnamese
        "Tháng Giêng|Tháng Hai|Tháng Ba|Tháng Tư|Tháng Năm|Tháng Sáu|Tháng Bảy|Tháng Tám|Tháng Chín|Tháng Mười|Tháng Mười Một|Tháng Mười Hai",
        "Thg1|Thg2|Thg3|Thg4|Thg5|Thg6|Thg7|Thg8|Thg9|Thg10|Thg11|Thg12",
        "Chủ Nhật|Thứ Hai|Thứ Ba|Thứ Tư|Thứ Năm|Thứ Sáu|Thứ Bảy",
        "CN|T2|T3|T4|T5|T6|T7",
        "SA|CH",
    ),
    0x3E: _names(  # Malay
        "Januari|Februari|Mac|April|Mei|Jun|Julai|Ogos|September|Oktober|November|Disember",
        "Jan|Feb|Mac|Apr|Mei|Jun|Jul|Ogo|Sep|Okt|Nov|Dis",
        "Ahad|Isnin|Selasa|Rabu|Khamis|Jumaat|Sabtu",
        "Ahd|Isn|Sel|Rab|Kha|Jum|Sab",
        "PG|PTG",
    ),
    0x4A: _names(  # Telugu
        "జనవరి|ఫిబ్రవరి|మార్చి|ఏప్రిల్|మే|జూన్|జులై|ఆగస్టు|సెప్టెంబర్|అక్టోబర్|నవంబర్|డిసెంబర్",
        "జన|ఫిబ్ర|మార్చి|ఏప్రి|మే|జూన్|జులై|ఆగ|సెప్టెం|అక్టో|నవం|డిసెం",
        "ఆదివారం|సోమవారం|మంగళవారం|బుధవారం|గురువారం|శుక్రవారం|శనివారం",
        "ఆది|సోమ|మంగళ|బుధ|గురు|శుక్ర|శని",
    ),
    0x61: _names(  # Nepali
        "जनवरी|फेब्रुअरी|मार्च|अप्रिल|मे|जून|जुलाई|अगस्त|सेप्टेम्बर|अक्टोबर|नोभेम्बर|डिसेम्बर",
        "जन|फेब|मार्च|अप्रिल|मे|जून|जुलाई|अग|सेप्ट|अक्ट|नोभ|डिस",
        "आइतवार|सोमवार|मङ्गलवार|बुधवार|बिहीवार|शुक्रवार|शनिवार",
        "आइत|सोम|मङ्गल|बुध|बिही|शुक्र|शनि",
        "पूर्वाह्न|अपराह्न",
    ),
}

_BY_REGION = {
    0x404: _names(  # Chinese, Taiwan
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "星期日|星期一|星期二|星期三|星期四|星期五|星期六",
        "週日|週一|週二|週三|週四|週五|週六",
        "上午|下午",
    ),
    0xC04: _names(  # Chinese, Hong Kong
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "星期日|星期一|星期二|星期三|星期四|星期五|星期六",
        "週日|週一|週二|週三|週四|週五|週六",
        "上午|下午",
    ),
    0x1004: _names(  # Chinese, Singapore
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月",
        "星期日|星期一|星期二|星期三|星期四|星期五|星期六",
        "周日|周一|周二|周三|周四|周五|周六",
        "上午|下午",
    ),
    0x807: _names(  # German, Switzerland
        "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember",
        "Jan|Feb|Mär|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez",
        "Sonntag|Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag",
        "So|Mo|Di|Mi|Do|Fr|Sa",
    ),
    0xC07: _names(  # German, Austria
        "Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember",
        "Jän|Feb|Mär|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez",
        "Sonntag|Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag",
        "So|Mo|Di|Mi|Do|Fr|Sa",
    ),
    0x80A: _names(  # Spanish, Mexico
        "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre",
        "ene.|feb.|mar.|abr.|may.|jun.|jul.|ago.|sep.|oct.|nov.|dic.",
        "domingo|lunes|martes|miércoles|jueves|viernes|sábado",
        "dom.|lun.|mar.|mié.|jue.|vie.|sáb.",
        "a. m.|p. m.",
    ),
    0x814: _names(  # Norwegian Nynorsk
        "januar|februar|mars|april|mai|juni|juli|august|september|oktober|november|desember",
        "jan.|feb.|mars|apr.|mai|juni|juli|aug.|sep.|okt.|nov.|des.",
        "søndag|måndag|tysdag|onsdag|torsdag|fredag|laurdag",
        "søn|mån|tys|ons|tor|fre|lau",
        "f.m.|e.m.",
    ),
    0x845: _names(  # Bangla, Bangladesh
        "জানুয়ারী|ফেব্রুয়ারী|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগস্ট|সেপ্টেম্বর|অক্টোবর|নভেম্বর|ডিসেম্বর",
        "জানু|ফেব|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগস্ট|সেপ্টেম্বর|অক্টোবর|নভেম্বর|ডিসেম্বর",
        "রবিবার|সোমবার|মঙ্গলবার|বুধবার|বৃহস্পতিবার|শুক্রবার|শনিবার",
        "রবি|সোম|মঙ্গল|বুধ|বৃহস্পতি|শুক্র|শনি",
    ),
    0x2801: _names(  # Arabic, Syria
        "كانون الثاني|شباط|آذار|نيسان|أيار|حزيران|تموز|آب|أيلول|تشرين الأول|تشرين الثاني|كانون الأول",
        "كانون الثاني|شباط|آذار|نيسان|أيار|حزيران|تموز|آب|أيلول|تشرين الأول|تشرين الثاني|كانون الأول",
        "الأحد|الإثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت",
        "الأحد|الإثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت",
        "ص|م",
    ),
}
"""Regions whose names differ from those of the main region of their language."""


def names_for(language_code: int) -> DateNames:
    """Names for a Windows language code; the low ten bits are the language, the rest the region."""
    region = _BY_REGION.get(language_code & 0xFFFF)
    return region or _BY_LANGUAGE.get(language_code & 0x3FF, ENGLISH)
