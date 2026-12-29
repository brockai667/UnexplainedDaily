# Dlhé video „nájdi rozdiel“ raz týždenne

Každú sobotu o 16:00 vyjde na kanáli [@unexplaineddaily667](https://www.youtube.com/@unexplaineddaily667) jedno 8 až 9-minútové video „nájdi rozdiel“. Beží to samo na GitHube, zadarmo a pri vypnutom PC. Do 30. 12. 2026 to bolo pripravené pre kanál EyeHeist v repe EntropyFactory; tam ostala už len zásoba videí.

**Ako to funguje**

1. Hotové epizódy čakajú v GitHub Release `zasoba-dlhe` v repe **EntropyFactory**. Každá má tri súbory: `<slug>.mp4` (1920x1080), `<slug>.jpg` (náhľad 1280x720, pod 2 MB) a `<slug>.txt` (prvý riadok titulok do 95 znakov, prázdny riadok, potom popis s kapitolami, hudbou a vetou, že obrázky vznikli pomocou AI).
2. Workflow **Dlhe video (najdi rozdiel)** sa spustí v piatok večer. Vezme epizódu s najnižším číslom, ktorá ešte nevyšla, nahrá ju ako súkromnú a naplánuje na sobotu 16:00. Zverejní ju YouTube sám. Druhý beh v noci na sobotu je záloha: keď je sobota obsadená, neurobí nič.
3. Čo vyšlo, je v `dlhe/stav.json`. Pred každým nahrávaním sa tam zapíše „rozrobené“, preto sa tá istá epizóda nenahrá dvakrát ani po páde. Keď si beh nie je istý, nenahrá nič, je červený a napíše, čo treba pozrieť.

**Ako pridať epizódu**

Súbory pomenuj napríklad `heist-004-nazov.mp4`, `.jpg` a `.txt` (číslo určuje poradie) a nahraj ich:

    gh release upload zasoba-dlhe heist-004-nazov.mp4 heist-004-nazov.jpg heist-004-nazov.txt -R brockai667/EntropyFactory

Potom spusti kontrolu: GitHub → UnexplainedDaily → Actions → Dlhe video (najdi rozdiel) → Run workflow → `kontrola`. Nič nemení, len vypíše, či platí prihlásenie, koľko epizód čaká, či majú všetko v poriadku a čo vyjde najbližšie.

**Keď je beh červený**

- *Zásoba je prázdna*: v sobotu nič nevyjde, treba pridať epizódu.
- *Token neplatí*: treba nový token účtu kanála v tajomstve `YOUTUBE_REFRESH_TOKEN` (na PC ho uloží `fabriky/zapni.py`; používajú ho aj chat reely).
- *Náhľad sa nenastavil*: video vyjde, ale bez nášho náhľadu. Na kanáli treba raz overiť telefón na youtube.com/verify, ďalší beh ho doplní.

Epizódu preskočíš tak, že jej slug pridáš do `vyradene` v `stav.json`. Generátor epizód je na PC v `D:/Praca/praca/nove-formaty/postavy-rozdiel`. Skúška bez internetu: `python dlhe/test_vydaj.py`.
