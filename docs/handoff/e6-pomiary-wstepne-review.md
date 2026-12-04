# E6 – review planu pomiaru wstępnego (architekt, 4.12.2026)

Plan: `e6-pomiary-wstepne-plan.md` (`d270d72`). **Werdykt: OK Z UWAGAMI** – U1 i U2 wprowadzić do planu przed B0 (krótki dopisek
w tym samym pliku, bez ponownego review, chyba że zmieni się układ). Granice A1–A3, `name: aip-bench`, brak sieci produkcji i haseł,
droga powrotu bez `-v`, testy plików – zgodne z `e6-decyzje.md`.

## Uwagi

- **U1 (ważna) – S1 nie może łapać E2-PLC1.** Seryjne błędy RS485 Findera (timeout → CRC, kody 161 / 166) dają sekundy bez wartości
  licznika niezależnie od naszego obciążenia. Wiek i odstępy w S1 oraz w `impact_report.sql` liczyć z metryki, którą collector zapisuje
  **co 1 s bez względu na stan licznika** (np. `meter_status` albo heartbeat PLC – sprawdzić w `data-model.md` / bazie, nie zgadywać).
  Sekundy z `meter_status ≠ 0` w każdej fazie raportować osobno, obok odstępów. Jeśli S1 zadziała w linii bazowej (Ollama zatrzymana)
  – pomiar nieważny, stop i raport, bez powtarzania tej nocy.
- **U2 (ważna) – pobieranie ok. 16 GB idzie przez `enp2s0`, to samo łącze 100 Mb/s co Modbus TCP do PLC.** Przy nasyceniu łącza
  rosną opóźnienia odczytów collectora. Dlatego w B0: 10 min sondy przed pobieraniem (odniesienie), sonda z S1–S3 aktywna przez całe
  pobieranie, modele po kolei (nie równolegle), zadziałanie S1 przerywa pobieranie (dokończenie po 22:00 tego samego dnia). W raporcie B0:
  czas pobierania i odstępy Findera w trakcie.
- **U3** – zapytanie sondy o wiek odczytu: ograniczone czasem (np. ostatnie 2 min, żeby nie dotykało skompresowanych chunków), czas
  samego zapytania zapisywany w CSV; to samo zapytanie działa w linii bazowej (koszt sondy jest w odniesieniu).
- **U4** – segfault bazy (K7aR-U1): podstawowe źródło `docker logs aip-timescaledb --since …` (`terminated by signal`). `journalctl -k`
  tylko jeśli czytelny bez `sudo`; jeśli nie – bez obchodzenia, wystarczy `docker logs`.
- **U5** – S4: jeśli strefa CPU nie ma punktu `passive`, próg = `temp1_crit` z `hwmon` sterownika `coretemp` minus 10 °C (odczyt w B0,
  wartość do raportu). Temperatura CPU na początku każdego modelu w fazie A zapisana w CSV (kolejność modeli może faworyzować pierwszy).
- **U6** – gdy tag modelu nie istnieje w bibliotece Ollamy (np. inna nazwa embeddingu): pominąć i zgłosić w raporcie B0, **bez podmiany**
  na inny model bez zgody Grzegorza.

## Decyzje do pytań planu

- **Próba w dzień – tak**, po B0, jedno pytanie na najmniejszym modelu, `BENCH_CPUS=2`, sonda z S1–S3 aktywna, potem `stop`.
- **Adres smartWARE** – ustalić w B0; niejednoznaczny → pytanie do Grzegorza (zasada 7).
- **Termin** – wtorek 8.12 od 22:00, rezerwa 9–10.12, B0 dzień wcześniej (poniedziałek 7.12) – zgodnie z planem, po potwierdzeniu Grzegorza.

Po „ok” Grzegorza: kolejność z rozdz. 8 planu (pliki + testy + reviewer → commit → B0 → commit digestu → wieczór → raport rano).
