# Chat reely: továreň

Chlapík píše AI chatu svoj problém, chat panikári. Všetko beží na GitHube, zadarmo a bez počítača.

**Denné vydávanie:** `.github/workflows/nove-video.yml` (`nove/denne.py`) zoberie každý deň jedno video zo zásoby, dá ho telefónu (TikTok o 4:00) a naplánuje YouTube a Instagram. Poradie a čo už vyšlo je v `nove/stav.json`. Prvé vyjde 30. 12. 2026.

**Ako to ide:** scenár `nove/epizody/chat-NNN-nazov.json` → hlasy → obraz → kontrola → hotové video v Release `zasoba` → denné zverejnenie.
Každý deň sa vyrobia najviac 2 nové videá, kým ich v zásobe nečaká 7. Poradie = číslo v názve.

## Pridať scenár
1. Napíš ho na PC podľa `SPOLOCNE-chat.md` do `D:/Praca/praca/nove-formaty/ai-chat-reels/scripts3/pribehy/`. Ideál je 120 až 145 slov, teda 42 až 54 sekúnd.
2. `python -X utf8 nove/chat/_sync.py --scenare` ho prenesie sem a očísluje. Prinesie aj nový hlasový motor, emoji a hotové zahrané hlasy.
3. Vyskúšaj ho na vetve `sklad` (nižšie). Do `main` ho spoj, až keď prejde kontrolou, inak by každý deň zbytočne zaberal miesto vo výrobe.

Poradie určuje zoznam `pribehy/poradie.json` (najlepší prvý), zvyšok ide podľa abecedy. Čo už vyšlo alebo leží v zásobe, má číslo navždy.
Nepovinné v scenári: `titulok` (do 60 znakov), `tags` (3 až 5), `hudba`, `bed` (`horror` alebo `sneaky`). Inak sa doplnia samy.

## Vyskúšať
- V cloude: napíš názvy do `nove/skuska.txt` a pushni vetvu `sklad`. Video, hárok snímok a kontrola budú v behu ako artefakt, nič sa nezverejní.
- Na PC len zvuk: `python -X utf8 nove/vyrob.py chat-009-bear-little-spoon --zvuk --out out`

## Čo musí spraviť Damián
- Povinné: nový kľúč z Bufferu do tajomstva `BUFFER_TOKEN` v tomto repe. Ten starý je z 26. 6. 2026 a kľúče platia 90 dní. Bez neho nepôjde Instagram ani YouTube, TikTok cez telefón áno.
- Nepovinné: `zapni.py` uloží `GEMINI_API_KEY` (lepšie zahrané hlasy, najviac 3 žiadosti na video, zadarmo) a priame nahrávanie na YouTube. Bez kľúča hovorí edge-tts.
- Účty sú v `nove/kanal.json`: YouTube, Instagram, TikTok cez telefón. Mená a popisy účtov na sieťach si prepíš sám.

## Keď niečo zlyhá
- Video neprejde kontrolou (`nove/chat/kontrola.py`): do zásoby nejde, beh je červený a napíše prečo. Na ďalší deň sa skúsi znova. Keď padá stále, uprav scenár alebo daj jeho názov do `vyradene` v `nove/stav.json`.
- Inštalácia na serveri zamrzne: po 2 minútach sa zabije a skúsi znova z hlavného servera Ubuntu, spolu trikrát. Hlas neodpovedá: skúša sa znova, potom zaskočí iný. Gemini zlyhá alebo je vyčerpané: hovorí edge-tts.
- Dochádzajú scenáre (5 a menej): beh vypíše varovanie. Motor (`nove/chat/engine3/`) sa tu nikdy neupravuje, len na PC, a prenesie ho `_sync.py`.
