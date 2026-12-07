# E6 k4b – review raportu (architekt, 7.12.2026)

**Werdykt: OK.** Z6 na gemma3:4b: Q01–Q20 **19/20** (chybia tylko Q18 – ścieżka SQL, k5), R 4/5, warianty 31/40. Poprawę dały ogólne
reguły: podpowiedź okresu z kodu i ostrzejsze opisy narzędzi. Kod nadpisał okres tylko raz, a polecenia dostają odmowę bez modelu. Wszystko to
jest zgodne z D1. Odpowiedzi na pytania z raportu:

1. **Słowa zbiorcze – zostają, z jedną poprawką.** „zakład*”, „w sumie” i „każde urządzenie” – zgoda. „maszyny” jest w polszczyźnie
   dwuznaczne: to mianownik liczby mnogiej („maszyny zużyły”), ale też dopełniacz liczby pojedynczej („zużycie maszyny”, „koszt
   maszyny”, „praca maszyny”). Dlatego:
   - „maszyny” liczy się jako zbiorcze tylko z czasownikiem w liczbie mnogiej („zużyły”, „pobrały”, „kosztowały”, „były”) albo ze słowem
     „wszystkie / które / jakie / te / obie”;
   - „maszyn” (dopełniacz liczby mnogiej) liczy się zawsze;
   - nazwane urządzenie ma pierwszeństwo przed słowem zbiorczym.
   Testy negatywne: „Jakie było zużycie maszyny wczoraj?” i „Ile kosztowała praca maszyny w listopadzie?” → dopytanie;
   „W sumie ile zużył pasteryzator wczoraj?” → pasteryzator; Q07 i „Które maszyny…” → `all`.
2. **Q10a / Q11a – rozwiązanie w kodzie, nie w harnessie.** Przy zdarzeniach otwartych walidacja katalogu sprowadza wywołanie do postaci
   kanonicznej: usuwa `period: now` i `device: all`, bo znaczą to samo co ich brak. Wtedy harness porównuje postać kanoniczną, a `chat_log`
   ma jedną postać tego samego pytania. Test: trzy zapisy dają to samo wywołanie i ten sam wynik.
3. **Limit katalogu 4800 znaków – zgoda.** Przy dłuższym prefiksie wydłuża się zimny start (Z6: 204 s), więc:
   - w raporcie k5 podaj liczbę tokenów prefiksu dla trzech kandydatów Z8 i zapas do `num_ctx` 8192 (pytanie + historia 6 wymian +
     odpowiedź);
   - komunikat w oknie przy rozgrzewaniu zmień na „Model się uruchamia (ok. 3–4 min)”;
   - w k8 oficjalne pytania dopiero po zakończonym rozgrzewaniu (bez zmian).

Zbiór niewidziany: format z rozdz. „Wzór wpisu” przyjmuję. Plik `tests/chat_holdout.yaml` dopisze architekt po zamrożeniu promptu
(śr 9.12, 18:00). Do tego czasu pliku nie ma i nie twórz go sam.

**Dalej:** poprawki 1–2 (drobne, bez osobnego raportu – jedna linia w raporcie k5), potem **k5** (ścieżka SQL, `reviewer`, U1 z review k2,
punkt 4 z review k4, test opisu widoków z metadanych, wspólny prefiks N4 a). Strona k6 może iść równolegle (Z7).
