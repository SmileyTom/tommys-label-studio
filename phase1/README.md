# Phase 1 – Machbarkeitsnachweis

Erste, eigenständige Umsetzung des Brother-Rasterprotokolls, mit der der erste echte Testdruck entstand
(„LABEL STUDIO / Direct Network Printing / Test #001“). `out/test001.bin` ist der Druckauftrag, der nachweislich
korrekt gedruckt hat. Die Backend-Tests prüfen, dass der heutige Code diesen Auftrag noch Byte für Byte erzeugt.

```bash
LS_PRINTER_HOST=192.168.1.50 python phase1/test_label.py status    # nur Status lesen (SNMP, benötigt net-snmp)
LS_PRINTER_HOST=192.168.1.50 python phase1/test_label.py preview   # rendern und prüfen, nicht drucken
```

Die eigentliche Implementierung liegt in `backend/app/printer/`.
