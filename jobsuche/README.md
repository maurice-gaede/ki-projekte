# Jobsuche über viele Portale

**Problem:** Für meine eigene Jobsuche hätte ich täglich ein Dutzend Portale einzeln durchsuchen müssen.

**Lösung:** Ein Skript, das alle Quellen auf einmal abfragt, die Ergebnisse vereinheitlicht, Dubletten entfernt und eine CSV ausgibt.

Quellen: Arbeitsagentur (offizielle API), StepStone, XING, Indeed und LinkedIn (über JobSpy) sowie die Remote-Boards Arbeitnow, Remotive, RemoteOK, Himalayas, Working Nomads und We Work Remotely.

```bash
pip install python-jobspy
python jobsuche.py "Customer Success Manager" "Berlin" --remote --out csm.csv
```

Portale mit Bot-Schutz werden bewusst nicht umgangen.
