# E6 – review wdrożenia 22.12 (architekt)

**Cofnięcie było zgodne z warunkiem.** Claude Code zrobił dobrze, że nie poszedł dalej. Wdrożenie i powrót przebiegły czysto.

## Ocena

- Jedyny błąd to Q13: model wybrał `idle_off_hours` zamiast `pump_condition`. Prompt i katalog mają pusty diff, a poprawki 2a–2d
  nie dotykają pytań o pompę. Najbardziej prawdopodobna przyczyna to niedeterminizm modelu przy innym stanie pamięci promptów,
  a nie regresja. Trzeba to jednak zmierzyć, a nie zakładać.
- Części (c) i (d) w Q13 nie przejdą na żadnej wersji od 14.12, bo próg jest przekroczony. To błąd oczekiwań harnessu, nie czatu.
  Oczekiwania (d) mają być liczone z danych (zasada z 10.12): przy przekroczonym progu wymagamy frazy o przekroczeniu i braku
  liczby dni.
- Ollama w trakcie wdrożenia: 80,6 % limitu, czyli o 0,6 pkt ponad próg, bez OOM. Odnotować; dalej obserwujemy.

## Decyzja (szybka ścieżka; „ok” Grzegorza = polecenie)

1. Q13 ×5 na obecnej produkcji (`e18b1e4`) – trafność wyboru narzędzia.
2. Poprawka harnessu: Q13 (c)/(d) zależne od stanu trendu (`target_reached` → fraza o przekroczeniu, bez liczby dni). Commit.
3. Ponowne wdrożenie `926a9a1` tą samą procedurą, potem Q13 ×5 i 20 pytań.
4. Gałąź zostaje, jeśli spełnione są oba warunki:
   - 20 pytań: poza Q13 żadne pytanie poprawne 11.12 nie jest błędne;
   - Q13: trafność narzędzia na gałęzi ≥ trafność na `e18b1e4` minus 1 (z 5).

   W przeciwnym razie: powrót do `aip-chat:e18b1e4` i `git revert -m 1 926a9a1`, tak żeby `main` zgadzał się z produkcją.

   Etap 6 zamykamy w obu przypadkach.
5. Holdout v2 i 3 pytania ręczne – tylko jeśli gałąź zostaje, informacyjnie.
