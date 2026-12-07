"""Dostawcy modelu językowego za wspólnym interfejsem LLMProvider (D1, D9).

base.py   – interfejs, odpowiedź, błędy, wpis historii wątku (k7: minimum; k4 rozszerza)
cloud.py  – Gemini przez Google AI Studio (k7, O1); domyślnie wyłączony (cloud.enabled: false)
select.py – wybór dostawcy dla jednego pytania: chmura tylko na wyraźne żądanie, nigdy jako zastępstwo modelu lokalnego
ollama.py, fake.py – k4
"""
