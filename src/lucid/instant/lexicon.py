"""Phrases the instant command parser understands, per language.

Each entry is ``(intent, example, patterns)``. A pattern is a small regular
expression matched against the whole request after folding (lower case,
Turkish diacritics removed, see ``lucid.textfold``), so the patterns are
written the way people type and are folded when they are compiled.

Conventions:

* a space matches any run of spaces;
* ``{n}`` is a number, ``{keys}`` a key or key combination, ``{name}`` a
  window or app name, ``{text}`` free text that must be in double quotes;
* order matters: the first pattern whose intent accepts the request wins,
  so specific phrases come before the catch-all ones at the end.

Only everyday commands belong here, and none of the fixed phrases quits an
app, deletes a file, sends or submits. Two entries take their content from
the user and do whatever that content does: "press ..." sends exactly the
keys named, and ``click "..."`` presses the control with that name. Both go
through the same safety guard as an action planned by a model.
"""

from __future__ import annotations

Entry = tuple[str, str, tuple[str, ...]]

_EN: tuple[Entry, ...] = (
    # scrolling
    (
        "scroll_down_small",
        "scroll down a little",
        (
            "scroll down a (?:little|bit)",
            "scroll a (?:little|bit) down",
            "(?:go )?down a (?:little|bit)",
        ),
    ),
    (
        "scroll_up_small",
        "scroll up a little",
        (
            "scroll up a (?:little|bit)",
            "scroll a (?:little|bit) up",
            "(?:go )?up a (?:little|bit)",
        ),
    ),
    ("scroll_down_big", "scroll down a lot", ("scroll down a lot", "scroll way down")),
    ("scroll_up_big", "scroll up a lot", ("scroll up a lot", "scroll way up")),
    (
        "scroll_down",
        "scroll down 5",
        ("scroll down(?: {n}(?: (?:times|notches|steps))?)?", "(?:go|move) down"),
    ),
    (
        "scroll_up",
        "scroll up",
        ("scroll up(?: {n}(?: (?:times|notches|steps))?)?", "(?:go|move) up"),
    ),
    ("page_down", "page down", ("page down", "next page")),
    ("page_up", "page up", ("page up", "previous page")),
    (
        "go_top",
        "go to the top",
        ("(?:scroll|go|jump) to (?:the )?top", "top of (?:the )?page"),
    ),
    (
        "go_bottom",
        "go to the bottom",
        ("(?:scroll|go|jump) to (?:the )?(?:bottom|end)", "(?:bottom|end) of (?:the )?page"),
    ),
    # tabs
    ("new_tab", "new tab", ("(?:open )?(?:a )?new tab",)),
    ("close_tab", "close tab", ("close (?:this |the )?tab",)),
    (
        "reopen_tab",
        "reopen closed tab",
        ("(?:reopen|restore) (?:the )?(?:closed |last )?tab",),
    ),
    ("next_tab", "next tab", ("next tab",)),
    ("prev_tab", "previous tab", ("(?:previous|prev) tab",)),
    # editing
    ("select_all", "select all", ("select (?:all|everything)",)),
    ("copy", "copy", ("copy(?: (?:that|this|it|selection))?",)),
    ("cut", "cut", ("cut(?: (?:that|this|it|selection))?",)),
    ("paste", "paste", ("paste(?: (?:that|it|here))?",)),
    ("undo", "undo", ("undo(?: (?:that|it))?",)),
    ("redo", "redo", ("redo(?: (?:that|it))?",)),
    ("save", "save", ("save(?: (?:it|this|file|the file))?",)),
    (
        "find",
        "find",
        ("find", "find (?:in|on) (?:the |this )?page", "search (?:in|on) (?:the )?page"),
    ),
    (
        "refresh",
        "refresh",
        ("refresh(?: (?:the |this )?page)?", "reload(?: (?:the |this )?page)?"),
    ),
    ("back", "go back", ("(?:go )?back",)),
    ("forward", "go forward", ("(?:go )?forward",)),
    # zoom
    ("zoom_in", "zoom in", ("zoom in",)),
    ("zoom_out", "zoom out", ("zoom out",)),
    ("zoom_reset", "reset zoom", ("reset (?:the )?zoom", "zoom reset", "actual size")),
    # windows
    ("minimize", "minimize", ("minimi[sz]e(?: (?:this |the )?window)?",)),
    ("maximize", "maximize", ("maximi[sz]e(?: (?:this |the )?window)?",)),
    ("show_desktop", "show desktop", ("show (?:the )?desktop",)),
    ("switch_window", "switch window", ("switch windows?", "next window", "alt tab")),
    # screen
    (
        "screenshot",
        "take a screenshot",
        (
            "(?:take a )?screenshot(?: to (?:the )?clipboard)?",
            "capture (?:the )?screen",
        ),
    ),
    # pointer
    ("double_click", "double click", ("double click(?: here)?",)),
    ("right_click", "right click", ("right click(?: here)?",)),
    ("middle_click", "middle click", ("middle click(?: here)?",)),
    ("click_element", 'click "Save"', ("click (?:on )?(?:the )?{text}(?: (?:button|link|tab))?",)),
    ("click", "click", ("(?:left )?click(?: here)?",)),
    # text and keys
    ("type", 'type "hello"', ("(?:type|write) {text}",)),
    ("press", "press ctrl+shift+t", ("(?:press|hit) {keys}",)),
    # windows and apps by name
    (
        "focus_window",
        "switch to chrome",
        (
            "switch to (?:the )?{name}(?: (?:window|app))?",
            "focus (?:on )?(?:the )?{name}(?: (?:window|app))?",
        ),
    ),
    (
        "open_app",
        "open notepad",
        ("(?:open|launch|start) (?:the )?{name}(?: (?:app|folder))?",),
    ),
    # follow-ups
    ("repeat_small", "a little more", ("a (?:little|bit) more", "(?:just )?a little")),
    (
        "repeat",
        "again",
        (
            "again",
            "more",
            "once more",
            "one more time",
            "(?:do it|do that) again",
            "repeat(?: (?:that|it))?",
        ),
    ),
)

_TR: tuple[Entry, ...] = (
    # kaydırma
    (
        "scroll_down_small",
        "biraz aşağı kaydır",
        (
            "biraz aşağı(?:ya)? (?:kaydır|in)",
            "aşağı(?:ya)? biraz (?:kaydır|in)",
        ),
    ),
    (
        "scroll_up_small",
        "biraz yukarı kaydır",
        (
            "biraz yukarı(?:ya)? (?:kaydır|çık)",
            "yukarı(?:ya)? biraz (?:kaydır|çık)",
        ),
    ),
    ("scroll_down_big", "çok aşağı kaydır", ("(?:çok|epey) aşağı(?:ya)? (?:kaydır|in)",)),
    ("scroll_up_big", "çok yukarı kaydır", ("(?:çok|epey) yukarı(?:ya)? (?:kaydır|çık)",)),
    (
        "scroll_down",
        "5 kez aşağı kaydır",
        (
            "(?:{n} (?:kez|kere|defa) )?(?:sayfayı )?aşağı(?:ya)? (?:kaydır|in)",
            "aşağı(?:ya)? {n} (?:kez|kere|defa) (?:kaydır|in)",
            "aşağı(?:ya)? (?:kaydır|in) {n}(?: (?:kez|kere|defa))?",
        ),
    ),
    (
        "scroll_up",
        "yukarı kaydır",
        (
            "(?:{n} (?:kez|kere|defa) )?(?:sayfayı )?yukarı(?:ya)? (?:kaydır|çık)",
            "yukarı(?:ya)? {n} (?:kez|kere|defa) (?:kaydır|çık)",
            "yukarı(?:ya)? (?:kaydır|çık) {n}(?: (?:kez|kere|defa))?",
        ),
    ),
    ("page_down", "sayfa aşağı", ("sayfa aşağı", "sonraki sayfa")),
    ("page_up", "sayfa yukarı", ("sayfa yukarı", "önceki sayfa")),
    (
        "go_top",
        "en başa git",
        (
            "(?:en )?başa (?:git|dön|çık)",
            "sayfanın başına (?:git|dön|çık)",
            "en üste (?:git|çık)",
        ),
    ),
    (
        "go_bottom",
        "en sona git",
        (
            "(?:en )?sona (?:git|in)",
            "sayfanın sonuna (?:git|in)",
            "en alta (?:git|in)",
        ),
    ),
    # sekmeler
    ("new_tab", "yeni sekme aç", ("yeni (?:bir )?sekme(?: aç)?",)),
    ("close_tab", "sekmeyi kapat", ("(?:bu )?sekmeyi kapat",)),
    (
        "reopen_tab",
        "kapanan sekmeyi geri aç",
        (
            "(?:kapanan |kapatılan |son )?sekmeyi (?:geri aç|geri getir|yeniden aç)",
            "kapanan sekmeyi aç",
        ),
    ),
    ("next_tab", "sonraki sekme", ("sonraki sekme(?:ye geç)?",)),
    ("prev_tab", "önceki sekme", ("önceki sekme(?:ye geç)?",)),
    # düzenleme
    ("select_all", "hepsini seç", ("(?:hepsini|tümünü|tamamını) seç",)),
    ("copy", "kopyala", ("(?:bunu |seçimi )?kopyala",)),
    # A bare "kes" also means "stop it", so cutting needs its object.
    ("cut", "seçimi kes", ("(?:bunu|seçimi|seçileni) kes",)),
    ("paste", "yapıştır", ("(?:buraya )?yapıştır",)),
    ("undo", "geri al", ("(?:bunu )?geri al",)),
    ("redo", "yinele", ("yinele", "ileri al")),
    ("save", "kaydet", ("(?:dosyayı |bunu )?kaydet",)),
    ("find", "bul", ("bul", "sayfada (?:bul|ara)")),
    ("refresh", "yenile", ("(?:sayfayı )?yenile",)),
    ("back", "geri git", ("geri(?: git| dön)?",)),
    ("forward", "ileri git", ("ileri(?: git)?",)),
    # yakınlaştırma
    ("zoom_in", "yakınlaştır", ("yakınlaştır",)),
    ("zoom_out", "uzaklaştır", ("uzaklaştır",)),
    (
        "zoom_reset",
        "yakınlaştırmayı sıfırla",
        ("yakınlaştırmayı sıfırla", "(?:gerçek|normal) boyut"),
    ),
    # pencereler
    (
        "minimize",
        "pencereyi küçült",
        ("(?:pencereyi )?(?:simge durumuna )?küçült",),
    ),
    ("maximize", "pencereyi büyüt", ("(?:pencereyi )?(?:büyüt|ekranı kapla)",)),
    ("show_desktop", "masaüstünü göster", ("masaüstünü göster",)),
    ("switch_window", "pencere değiştir", ("pencere değiştir", "sonraki pencere")),
    # ekran
    (
        "screenshot",
        "ekran görüntüsü al",
        (
            "ekran görüntüsü al",
            "ekranı yakala",
            "ekran görüntüsünü panoya (?:al|kopyala)",
        ),
    ),
    # fare
    ("double_click", "çift tıkla", ("(?:buraya )?çift tıkla",)),
    ("right_click", "sağ tıkla", ("(?:buraya )?sağ tıkla",)),
    ("middle_click", "orta tıkla", ("(?:buraya )?orta tıkla",)),
    (
        "click_element",
        '"Kaydet" düğmesine tıkla',
        (
            "{text}(?:'[a-z]{1,4})? (?:düğmesine |butonuna |bağlantısına |sekmesine )?tıkla",
            "{text}(?:'[a-z]{1,4})? (?:düğmesine|butonuna|bağlantısına) bas",
        ),
    ),
    ("click", "tıkla", ("(?:buraya )?(?:sol )?tıkla",)),
    # metin ve tuşlar
    ("type", '"merhaba" yaz', ("{text} yaz", "yaz {text}")),
    (
        "press",
        "ctrl+s tuşlarına bas",
        ("{keys}(?:'[a-z]{1,3})? (?:tuşuna |tuşlarına )?bas",),
    ),
    # ada göre pencere ve uygulama
    (
        "focus_window",
        "chrome'a geç",
        # The name carries the dative ending ("chrome'a", "worde"); a bare
        # "... geç" also means "skip it" and is left to the model.
        ("{name} (?:penceresine|uygulamasına) geç", "{name}'?[ny]?[ae] geç"),
    ),
    ("open_app", "not defterini aç", ("{name} aç",)),
    # devam
    ("repeat_small", "biraz daha", ("(?:biraz|azıcık) daha",)),
    (
        "repeat",
        "tekrar",
        (
            "tekrar(?:la)?",
            "yine",
            "daha",
            "bir daha",
            "bir (?:kez|kere|defa) daha",
            "aynısını(?: yap)?",
        ),
    ),
)

LEXICON: dict[str, tuple[Entry, ...]] = {"en": _EN, "tr": _TR}
