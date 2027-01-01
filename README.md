<p align="center">
  <img src="brand/logo.svg" alt="HomeOn" width="520">
</p>

<h1 align="center">HomeOn Energy Manager</h1>

<p align="center">
  Inteligentny manager energii dla Home Assistant, instalacji fotowoltaicznej, magazynu energii i taryf dynamicznych.
</p>

<p align="center">
  <a href="https://github.com/maleikap/homeon-energy-manager/releases"><img src="https://img.shields.io/github/v/release/maleikap/homeon-energy-manager" alt="Latest release"></a>
  <a href="https://github.com/maleikap/homeon-energy-manager"><img src="https://img.shields.io/badge/Home%20Assistant-HACS-41BDF5" alt="Home Assistant HACS"></a>
  <a href="https://buycoffee.to/homeon"><img src="https://img.shields.io/badge/Support%20HomeOn-BuyCoffee-F6C344" alt="Support HomeOn on BuyCoffee"></a>
</p>

## Przeznaczenie

HomeOn Energy Manager analizuje produkcję PV, zużycie domu, stan magazynu, prognozę pogody oraz dynamiczne ceny energii. Na tej podstawie planuje ładowanie, wykorzystanie i sprzedaż energii oraz może bezpiecznie sterować falownikiem.

Najważniejsze funkcje:

- bieżący bilans PV, domu, sieci i magazynu,
- planowanie ładowania i sprzedaży według cen energii,
- wyznaczanie celów SOC magazynu,
- prognozowanie potrzeb energetycznych domu,
- wykorzystanie prognozy produkcji PV,
- ocena jakości rzeczywistej produkcji PV,
- przygotowanie miejsca przed tanią lub ujemną ceną,
- ochrona minimalnego i awaryjnego SOC,
- niezależna ochrona niskiego i wysokiego napięcia baterii,
- automatyczne pełne ładowanie magazynu raz w miesiącu,
- uczenie typowego zużycia domu,
- diagnostyka danych i tryb `SAFE MODE`,
- bezpieczne sterowanie falownikiem Deye,
- tryb testowy `dry-run`.

Dom i bezpieczeństwo magazynu zawsze mają pierwszeństwo przed handlem energią.

## Wymagane elementy

| Element | Zastosowanie |
| --- | --- |
| Home Assistant 2025.1 lub nowszy | Środowisko uruchomieniowe |
| HACS | Automatyczna instalacja i aktualizacja integracji |
| Instalacja PV z magazynem energii | Źródło produkcji, SOC i mocy baterii |
| Integracja falownika Deye/Solarman lub zgodna | Odczyty instalacji oraz sterowanie falownikiem |
| Integracja taryfy dynamicznej | Aktualne ceny zakupu i sprzedaży energii |

## Integracje zalecane do pełnej funkcjonalności

### HomeOn Pro — pilotaż bilansu wspólnego przyłącza

W opcjach **HomeOn Pro — źródło bilansu (podgląd)** wybierz sumę Grid Power dwóch lub więcej niezależnych Deye albo encję zewnętrznego licznika. Każdą encję Deye wybierz tylko raz, w grupie odpowiadającej jej znakowi. Sumowania używaj tylko wtedy, gdy falowniki mierzą różne gałęzie i razem obejmują całe przyłącze. Dwa różne identyfikatory encji mogą pokazywać ten sam fizyczny licznik; nie sumuj ich.

Licznik zewnętrzny zastępuje sumę. Odczyty muszą podawać moc w W, kW lub MW i być zgłoszone przez Home Assistant w ostatnich 120 sekundach. Gdy któregoś brakuje, bilans jest niedostępny zamiast zastępowania brakującej wartości zerem. Diagnostyka **Pro — status bilansu przyłącza** pokazuje także użyte odczyty z ujednoliconym znakiem. Pilotaż tylko odczytuje dane; nie zmienia sterowania ani zabezpieczeń i nie aktywuje opłat.

### HomeOn Pro — wspólna zgoda eksportu PV dla dwóch Deye

Osobny, domyślnie wyłączony tryb pozwala sterować **Solar Sell** dwóch niezależnych Deye na jednym przyłączu. Nie używa `Export First`, nie sprzedaje energii z baterii i nie steruje Time of Use, zakupem energii, ładowaniem ani prądami magazynów. Po włączeniu zastępuje dotychczasowe sterowanie pierwszym falownikiem. Lokalne programy i zabezpieczenia falowników pozostają w użyciu, a indywidualne funkcje wykonawcze HomeOn (m.in. ładowanie miesięczne i w tanich godzinach) nie są wykonywane w tym trybie. Nie należy jednocześnie używać trybu handlu baterią, zarabiania ani Huawei AC.

1. Wskaż zweryfikowane źródło bilansu: dwa pomiary osobnych gałęzi albo jeden zewnętrzny licznik całego przyłącza. Potwierdź pokrycie, znaki importu/eksportu i brak podwójnego pomiaru.
2. Przypisz do każdego Deye własny przełącznik Solar Sell, stan pracy sieci (binarny, `on` = jest sieć), tryb pracy i odczyt rzeczywistej nastawy **Max Sell Power** z jednostką W, kW lub MW. Pierwszy Deye używa dotychczasowych pól Solar Sell, trybu i obecności sieci. Encje każdego zestawu muszą należeć do właściwego urządzenia w rejestrze HA.
3. Ustaw faktycznie dopuszczalny **łączny limit eksportu [W]**. Przed potwierdzeniem sprawdź na instalacji, że sprzętowe limity obu urządzeń są skuteczne w używanym trybie i że ich suma nie przekracza limitu przyłącza z uwzględnieniem innych źródeł. HomeOn nie zapisuje nastaw limitów ani nie zastępuje niezależnego sprzętowego ograniczenia eksportu.
4. Włącz opcję grupową i sprawdź diagnostykę w `dry-run`. Zgoda na eksport wymaga dnia, dodatniej ceny co najmniej równej progowi **Cena dobrej sprzedaży**, aktualnych odczytów i potwierdzonych nastaw obu falowników. W trybie rzeczywistym HomeOn włącza Solar Sell kolejno; przy przekroczeniu limitu, braku pomiaru lub zaniku sieci próbuje wyłączyć Solar Sell w obu. Utrata łączności może uniemożliwić zapis — zabezpieczenia sprzętowe muszą działać niezależnie od Home Assistant.

Przed wyłączeniem rzeczywistego sterowania sprawdź obie nastawy Solar Sell. Przełączenie na `dry-run` lub wyłączenie sterowania nie cofa komend już przyjętych przez falowniki.

### Huawei po AC i magazyn Deye

W opcjach HomeOn włącz **Ładowanie Deye z nadwyżki Huawei po AC**. Wybierz surową moc czynną Huawei (np. `sensor.inwerter_moc_czynna`), zostaw **100 W** rezerwy dla garażu albo ustaw własną i wpisz bezpieczny prąd **po stronie baterii** według limitów Deye oraz BMS. Domyślne **0 A** wstrzymuje tryb. Nie podawaj encji obliczonej nadwyżki — HomeOn sam odlicza rezerwę. Dotychczasową encję PV Deye pozostaw osobno.

Tryb wymaga `sun.sun`, potwierdzonej obecności sieci, świeżego odczytu napięcia całego magazynu oraz działających encji Deye: Grid Charge, maksymalnego prądu ładowania, trybu pracy i aktywnego programu Time of Use (opcja Grid/No Grid i docelowy SOC). Najpierw sprawdź **dry-run**. Ładowanie zostaje włączone dopiero po odczytaniu wymaganych nastaw w Home Assistant. Nastawy wysyła wyłącznie sterownik HomeOn; druga automatyzacja HA nie powinna jednocześnie zmieniać Grid Charge, Time of Use ani prądu Deye.

Opcję **Pomiar mocy na przyłączu obejmuje także Huawei** zaznacz dopiero po porównaniu odczytów: przy podobnym obciążeniu wzrost produkcji Huawei powinien zmniejszać import albo zwiększać eksport w encji mocy sieci. Sprawdź również znak importu/eksportu. Pstryk jest źródłem cen, nie chwilowej mocy. Bez potwierdzonego pomiaru HomeOn użyje szacunku (produkcja Huawei minus rezerwa); **import z sieci jest możliwy**. Przy utracie potwierdzonego pomiaru tryb wstrzyma ładowanie zamiast przełączyć się na szacunek. Nawet przy pomiarze chwilowy import może wystąpić między odczytami.

Encje diagnostyczne **Huawei AC** pokazują moc, nadwyżkę, zadany limit prądu, import i eksport (tylko z potwierdzonego pomiaru) oraz powód wstrzymania. Wieczorem produkcja Huawei wynosi w planie 0 W. W dzień brak aktualnego odczytu zatrzymuje ten tryb. Zaplanowane tanie zakupy, miesięczny cykl i zabezpieczenia nadal mają pierwszeństwo. Przed wyłączeniem całego sterowania HomeOn lub przejściem na dry-run, podczas aktywnego ładowania wyłącz najpierw sam tryb Huawei i potwierdź wyłączenie Grid Charge w Deye (o ile inny plan nie wymaga ładowania).

### Pstryk AIO

Pstryk AIO jest domyślnym i automatycznie wykrywanym źródłem cen. Manager korzysta bezpośrednio z encji:

- `sensor.pstryk_aio_obecna_cena_zakupu_pradu`,
- `sensor.pstryk_aio_cena_zakupu_pradu_jutro`,
- `sensor.pstryk_aio_obecna_cena_sprzedazy_pradu`,
- `sensor.pstryk_aio_cena_sprzedazy_pradu_jutro`.

Z atrybutów `today_prices` i `tomorrow_prices` pobierany jest godzinowy harmonogram obejmujący dziś i jutro. Dzięki temu decyzje o ładowaniu, oczekiwaniu oraz sprzedaży używają rzeczywistej ceny zakupu i sprzedaży Pstryk AIO. Jeżeli Pstryk AIO nie jest dostępny, Manager użyje sensora wybranego w konfiguracji. Ręczny wybór zapisany później w opcjach integracji ma pierwszeństwo.

Manager nie korzysta z dziennego kosztu ani dziennej wartości sprzedaży jako aktualnej ceny. Te encje są przeznaczone do prezentacji bilansu finansowego w HomeOn Energy Card.

Starsza integracja `Pstryk-all-in-one` korzysta z wyłączonego API i może zwracać błędy `403`, `404` lub `auth_test_failed`. HomeOn automatycznie obsługuje również aktualną integrację `balgerion/ha_Pstryk`, która korzysta z endpointu `unified-metrics` i udostępnia encje:

- `sensor.pstryk_current_buy_price`,
- `sensor.pstryk_current_sell_price`,
- `sensor.pstryk_json_buy`,
- `sensor.pstryk_json_sell`.

W opcjach integracji Pstryk należy włączyć **sensory JSON z cenami**. Zwykłe sensory `current_*` udostępniają w atrybucie `All prices` tylko bieżący dzień, natomiast sensory JSON zawierają także ceny jutra. HomeOn dołącza je automatycznie do harmonogramu, dzięki czemu wieczorem może zaczekać ze sprzedażą na droższą godzinę następnego poranka. Obsługiwane są również encje z końcówkami `_2`, `_3` itd. Jeżeli stare encje Pstryk AIO są niedostępne, a nowe sensory istnieją, Manager przełączy się na nie automatycznie bez ponownej konfiguracji strategii.

### Prognoza produkcji PV

Do dokładnego planowania magazynu zalecana jest jedna z integracji:

- Forecast.Solar,
- Solcast PV Forecast,
- inne źródło udostępniające prognozę produkcji dzisiaj i jutro.

Brak prognozy nie blokuje uruchomienia integracji, ale ogranicza jakość planowania. Encja **Status źródła prognozy PV** odróżnia brak konfiguracji lub odczytu od poprawnej prognozy 0 kWh. Pokazuje też, czy źródło jest dostępne oddzielnie dla dziś i jutra.

### Integracja falownika

HomeOn Energy Manager potrzebuje co najmniej:

- SOC magazynu,
- mocy baterii,
- mocy PV,
- mocy domu,
- mocy sieci,
- opcjonalnie: stanu połączenia z siecią albo napięcia fazy do wykrywania OFF-GRID,
- przełącznika ładowania z sieci,
- przełącznika eksportu nadwyżki,
- nastawy maksymalnego prądu ładowania,
- nastawy maksymalnego prądu rozładowania.

Do pełnego sterowania Deye potrzebna jest również encja trybu pracy falownika. Jej `entity_id` oraz dokładne nazwy opcji sprzedaży i normalnej pracy wybiera się w konfiguracji HomeOn. Domyślne wartości to `select.inverter_work_mode`, `Export First` i `Zero Export To CT`, ale nie muszą tak samo nazywać się w każdej wersji integracji lub firmware Deye.

W zwykłej pracy i podczas wybranych najgorszych godzin manager ustawia `Zero Export To CT`, aby falownik zasilał dom i ładował magazyn. Przed tymi godzinami tryb `PV_PRICE_EXPORT` używa `Export First` z zablokowanym rozładowaniem baterii: bieżąca produkcja PV trafia do domu i sieci, a magazyn zachowuje wolne miejsce na późniejsze ładowanie. Tak samo działa oczekiwanie z baterią na lepszą cenę sprzedaży. Przy dodatniej cenie manager włącza `Sell Solar`, a przy cenie zerowej lub ujemnej go wyłącza. Manager nigdy nie zmienia nastawy `Solar Sell Power`, także podczas sprzedaży baterii i przygotowania miejsca przed ceną ujemną. Właściwy limit eksportu należy ustawić bezpośrednio w Deye.

Nazwy encji zależą od użytej integracji falownika i konfiguracji Home Assistant.

### Programy Time of Use Solarman

HomeOn automatycznie rozpoznaje standardowe encje Deye/Sunsynk oraz profil Solarman wykorzystujący:

- `select.ss_prog1_time` … `select.ss_prog6_time`,
- `select.ss_prog1_charge` … `select.ss_prog6_charge`,
- `number.ss_prog1_capacity` … `number.ss_prog6_capacity`,
- `switch.ss_use_timer`,
- `switch.ss_grid_charge_enabled` jako zapasową globalną zgodę na ładowanie z sieci, gdy skonfigurowana standardowa encja nie istnieje.

Manager odczytuje godzinę rozpoczęcia każdego programu z jego bieżącego stanu, dlatego nakładające się listy `options` nie powodują błędnego wyboru slotu. Obsługiwane są godziny co 15 minut, zapis z zerem i bez zera na początku oraz program obejmujący przejście przez północ. HomeOn nie zmienia godzin granicznych. Dla aktywnego programu ustawia wyłącznie dozwoloną opcję ładowania i jego cel SOC.

Przy włączonym sterowaniu binarny `switch.ss_use_timer` jest utrzymywany w stanie `on`. Kalendarz `select.inverter_time_of_use` dla standardowego profilu jest tylko odczytywany: HomeOn wyświetla np. `Week`, ale nie zmienia wyboru dni. W dry-run HomeOn jedynie pokazuje planowane zmiany. Aktywny program, jego początek oraz bieżący SOC pozostają widoczne w diagnostyce również wtedy, gdy rzeczywiste sterowanie falownikiem jest wyłączone.

### Praca OFF-GRID

W konfiguracji integracji warto wskazać encję **Obecność sieci / napięcie sieci**. Może to być `binary_sensor` informujący o połączeniu z siecią, tekstowy sensor stanu Deye albo sensor napięcia fazy. Odczyt napięcia do 50 V oznacza OFF-GRID, a od 80 V obecność sieci.

Dla standardowej pary `sensor.inverter_grid_power` i `sensor.inverter_grid_voltage_l1` HomeOn wykrywa sensor napięcia automatycznie. Przy niestandardowych nazwach lub kilku falownikach należy wskazać właściwą encję ręcznie w konfiguracji integracji.

HomeOn celowo nie rozpoznaje zaniku sieci wyłącznie po mocy sieci równej `0 W`, ponieważ taki sam odczyt występuje podczas poprawnego bilansowania Zero Export.

Po wykryciu OFF-GRID manager:

- wyłącza ładowanie z sieci i eksport,
- wyłącza decyzje handlowe niezależnie od ceny,
- ustawia normalny tryb własnego zużycia odpowiedni dla instalacji CT lub LOAD,
- pozostawia pełny prąd ładowania i rozładowania, aby PV najpierw zasilało dom, a nadwyżka ładowała magazyn,
- ustawia aktywny program Time of Use na `No Grid` i minimalny SOC falownika.

Przy pełnym magazynie prąd ładowania jest nadal blokowany. W OFF-GRID jest to konieczne: po zasileniu domu nadwyżki nie można ani zapisać w baterii, ani oddać do sieci.

## Instalacja przez HACS

1. W HACS otwórz menu repozytoriów niestandardowych.
2. Dodaj repozytorium jako typ **Integracja**:

```text
https://github.com/maleikap/homeon-energy-manager
```

3. Pobierz HomeOn Energy Manager.
4. Uruchom ponownie Home Assistant.
5. Przejdź do **Ustawienia → Urządzenia i usługi → Dodaj integrację**.
6. Wyszukaj **HomeOn Energy Manager**.

HACS instaluje integrację automatycznie. Nie należy ręcznie kopiować plików do `/config/custom_components`.

## Konfiguracja

Podczas dodawania integracji należy wskazać:

- typ instalacji: **CT** albo **LOAD**,
- sensory SOC, mocy baterii, PV, domu i sieci,
- sensory aktualnej ceny zakupu i sprzedaży,
- opcjonalne sensory prognozy PV,
- pojemność magazynu energii,
- minimalny i awaryjny SOC,
- kierunki znaków mocy baterii i sieci,
- encje sterujące falownikiem.

Po instalacji sterowanie falownikiem jest wyłączone, a `dry-run` włączony. Pozwala to sprawdzić decyzje managera przed wysłaniem rzeczywistych poleceń.

### Tryb zarabiania

Przełącznik **HomeOn Tryb zarabiania** rozszerza tryb handlu baterią o pełne rozliczenie arbitrażu. Aby działał, muszą być włączone: sterowanie falownikiem, tryb handlu baterią oraz tryb zarabiania.

HomeOn porównuje najlepszą cenę sprzedaży z najtańszą ceną zakupu w harmonogramie 24 godzin. Od przychodu odejmuje:

- koszt energii potrzebnej do późniejszego uzupełnienia magazynu,
- straty wynikające ze sprawności ładowania i rozładowania,
- ustawiony koszt cyklu baterii.

Magazyn nie musi być pełny. HomeOn kieruje sprzedaż do najlepszego opłacalnego okna cenowego. Gdy późniejszy zakup — po uwzględnieniu obu sprawności i kosztu cyklu — nadal daje wymagany zysk, manager może sprzedać użyteczną energię aż do minimalnego SOC falownika. W pozostałych przypadkach pozostawia dynamiczną rezerwę domu i nocy.

Po rzeczywistym potwierdzeniu eksportu HomeOn zapamiętuje SOC sprzed sprzedaży. Jeżeli PV nie odtworzy magazynu, energia jest odkupywana tylko w najtańszych wymaganych godzinach przed kolejnym porankiem i tylko poniżej wyliczonej maksymalnej opłacalnej ceny. Poza wybranymi godzinami ładowania Time of Use wraca do minimalnego SOC, aby bateria mogła zasilać dom. Sam dry-run nie uzbraja odkupienia. Bez kompletnego harmonogramu cen tryb zarabiania nie wykonuje takiego cyklu.

Encje i parametry można później zmienić przez **Ustawienia → Urządzenia i usługi → HomeOn Energy Manager → Konfiguruj**, bez usuwania integracji. W tym miejscu można również dopasować encję trybu pracy falownika oraz dokładne nazwy opcji Deye.

### Typ instalacji CT lub LOAD

- **CT** — wybierz, gdy część odbiorników jest podłączona po stronie GRID i falownik mierzy cały obiekt przekładnikami CT. HomeOn uwzględnia bilans CT i w normalnej pracy używa `Zero Export To CT`.
- **LOAD** — wybierz, gdy wszystkie odbiorniki są podłączone za wyjściem LOAD falownika i instalacja nie ma przekładników CT. HomeOn korzysta bezpośrednio z mocy LOAD i w normalnej pracy używa `Zero Export To Load`.

W instalacji LOAD niewielki ujemny odczyt mocy domu od `-100 W` do `0 W` jest traktowany jako tolerancja pomiarowa i nie uruchamia `SAFE MODE`. Większa wartość ujemna nadal jest zgłaszana jako błąd danych.

Ustawiając pojemność magazynu, należy sprawdzić również **Zużycie nocne** i **Margines bezpieczeństwa nocy**. Jeżeli zużycie nocne pomnożone przez margines jest równe pojemności magazynu lub ją przekracza, rezerwa zostanie ograniczona do 95% i może zablokować zmienność celów SOC. HomeOn pokaże wtedy ostrzeżenie diagnostyczne.

### Pojemność magazynu

W urządzeniu **HomeOn Energy Manager** dostępna jest encja:

```text
number.homeon_pojemnosc_magazynu
```

Należy w niej ustawić rzeczywistą użyteczną pojemność całego magazynu w kWh. Wartość zapisuje się automatycznie i jest od razu używana do obliczania celów SOC, wolnego miejsca i energii dostępnej do sprzedaży.

Dla magazynu 15 kWh i SOC 27%:

- energia w magazynie wynosi około 4,05 kWh,
- wolne miejsce wynosi około 10,95 kWh.

Są to dwie różne wartości.

### Progi ekonomiczne

Najważniejsze ustawienia dostępne jako encje `number`:

- **Cena dobrej sprzedaży** — minimalna cena pozwalająca rozpocząć sprzedaż,
- **Cena taniego ładowania** — maksymalna cena zwykłego ładowania z sieci,
- **Minimalny zysk arbitrażu** — minimalny przewidywany zysk ze sprzedaży,
- **Koszt cyklu baterii** — koszt uwzględniany przy ocenie opłacalności.

Dobra cena sprzedaży ma pierwszeństwo przed zwykłym tanim ładowaniem. Ładowanie przy cenie ujemnej, `SAFE MODE` i awaryjny SOC pozostają nadrzędnymi zabezpieczeniami.

### Ochrona napięciowa magazynu

HomeOn może używać napięcia całego magazynu jako drugiego zabezpieczenia, niezależnego od SOC. Encję napięcia wybiera się w konfiguracji integracji; standardowa `sensor.inverter_battery_voltage` jest wykrywana automatycznie. Niskie napięcie zatrzymuje rozładowanie i sprzedaż oraz w instalacji on-grid uruchamia odbudowę baterii. Wysokie napięcie natychmiast zatrzymuje ładowanie, także przy aktywnym cyklu miesięcznym.

Domyślne progi są wyliczane z encji **Napięcie nominalne baterii**. Wartość `0 V` w czterech encjach progów oznacza automat: niski STOP 84%, niski powrót 90%, wysoki powrót 108% i wysoki STOP 112% napięcia nominalnego. Można zamiast tego wpisać własne napięcia. Dla magazynu HV trzeba ustawić jego rzeczywiste napięcie nominalne; jeżeli odczyt nie pasuje do konfiguracji, manager pokazuje ostrzeżenie i nie stosuje przypadkowych progów LV.

### Miesięczne ładowanie do pełna

Przełącznik **Miesięczne ładowanie do pełna** jest domyślnie włączony. Raz w każdym miesiącu kalendarzowym manager ustawia cel 100% SOC. Najpierw próbuje wykonać cykl z nadwyżki PV albo w najtańszych godzinach znanych z harmonogramu ceny zakupu. Jeżeli harmonogram cen jest niedostępny, po siódmym dniu miesiąca używa nocnego okna zastępczego między 01:00 a 05:00.

Osiągnięcie 100% z samego PV również zalicza cykl. Data wykonania jest zapisywana trwale, dlatego restart Home Assistant nie uruchamia drugiego pełnego ładowania w tym samym miesiącu. OFF-GRID, `SAFE MODE`, ceny ujemne i ochrona awaryjnego SOC zachowują wyższy priorytet. Status, wybrane godziny, brakującą energię i ostatnie wykonanie pokazują osobne sensory diagnostyczne.

### Ładowanie w najgorszych godzinach sprzedaży

Przy dużej prognozie produkcji PV manager nie zapełnia magazynu od rana. Analizuje dzisiejszy harmonogram ceny sprzedaży i wybiera 2–3 najgorsze pozostałe godziny.

Przykład:

- prognoza PV: 50 kWh,
- pojemność magazynu: 15 kWh,
- rano magazyn ma jeszcze wolne miejsce.

HomeOn działa wtedy następująco:

1. Poza najgorszymi godzinami ustawia `Export First` i sprzedaje bieżącą nadwyżkę PV.
2. Nie wymusza rozładowania magazynu tylko po to, aby eksportować PV.
3. W 2–3 godzinach z najniższą ceną sprzedaży ustawia `Zero Export To CT`.
4. Wyłącza ładowanie z sieci i kieruje nadwyżkę PV do magazynu.
5. Po zakończeniu taniego okna ponownie pozwala sprzedawać produkcję.

Liczba godzin jest dobierana automatycznie:

- na podstawie wolnego miejsca do 95% SOC,
- na podstawie prognozowanej średniej mocy PV,
- minimum 2 i maksimum 3 godziny.

Strategia uruchamia się, gdy prognoza PV wynosi co najmniej 150% pojemności magazynu i nie mniej niż 20 kWh. Wymaga włączonego trybu handlu baterią oraz harmonogramu ceny sprzedaży w atrybutach sensora taryfy.

Cena używana do decyzji jest pobierana z przedziału harmonogramu odpowiadającego bieżącej godzinie. Wpis godzinowy, np. `15:00`, obowiązuje aż do `15:59`. Stan encji jest używany jako bezpieczny fallback tylko wtedy, gdy w harmonogramie brakuje bieżącego przedziału. Źródło można sprawdzić w encji `Źródło ceny sprzedaży`.

Po zakończeniu wybranych najgorszych godzin strategia zwalniania miejsca zostaje zamknięta. Jeżeli bieżący przedział jest najlepszym opłacalnym oknem sprzedaży, manager może rozpocząć sprzedaż magazynu również wtedy, gdy cena jest nieznacznie niższa od ręcznie ustawionego progu `Cena dobrej sprzedaży`.

Strategia działa kolejno: przed najgorszymi godzinami `PV_PRICE_EXPORT` sprzedaje bieżącą produkcję i zachowuje miejsce w magazynie; w wybranych najgorszych godzinach `PV_LOW_PRICE_CHARGE` ładuje baterię z PV; po ich zakończeniu `WAIT_BETTER_SELL_PRICE` zachowuje energię baterii i może sprzedawać bieżącą nadwyżkę PV; w najlepszym opłacalnym oknie `SELL_BATTERY_HIGH_PRICE` sprzedaje dostępną energię magazynu.

### Optymalizator 24 h

Optymalizator łączy godzinowy harmonogram cen z wyuczonym profilem zużycia domu i produkcji PV. Oblicza dynamiczny cel SOC, ilość energii możliwą do sprzedaży, wymagany czas rozładowania, przewidywany zysk oraz zalecany moment rozpoczęcia sprzedaży. Jeżeli pełna sprzedaż nie zmieściłaby się w najlepszej godzinie, manager może rozpocząć ją wcześniej tylko wtedy, gdy bieżąca cena wynosi co najmniej 95% najlepszej ceny w analizowanym okresie. Porównanie obejmuje pełne 24 godziny, więc sam ręczny próg sprzedaży nie uruchomi baterii przed wyraźnie lepszym oknem. Prognoza PV jest automatycznie korygowana na podstawie stosunku rzeczywistej produkcji do prognozy z poprzednich dni.

Nowe parametry pozwalają ustawić sprawność ładowania i rozładowania oraz napięcie nominalne baterii. Domyślne wartości to odpowiednio 94%, 94% i 51,2 V.

### Zdarzenia i powiadomienia

Przy zmianie trybu lub statusu wykonania komend manager emituje zdarzenie `homeon_energy_manager_decision`. Dane zdarzenia zawierają tryb, powód, SOC, cenę sprzedaży, następną akcję, jej godzinę oraz status potwierdzenia Deye. Zdarzenie można wykorzystać jako wyzwalacz automatyzacji Home Assistant wysyłającej powiadomienie mobilne albo wiadomość Telegram.

Wybrane godziny i aktualną decyzję pokazują sensory:

- **Strategia cenowa PV**,
- **Najgorsze godziny sprzedaży PV**,
- **Powód strategii cenowej PV**,
- **Liczba godzin ładowania PV**.

## Bezpieczne uruchomienie

1. Ustaw właściwą pojemność magazynu.
2. Sprawdź kierunki mocy baterii i sieci.
3. Pozostaw `dry-run` włączony.
4. Obserwuj tryb EMS, decyzję i plan zmian Deye.
5. Sprawdź działanie ładowania oraz wyłączenia eksportu.
6. Dopiero po weryfikacji włącz sterowanie falownikiem.

Jeżeli wymagane dane są nieaktualne lub niepoprawne, manager przechodzi do `SAFE MODE` i ogranicza wykonywanie poleceń.

## Brakujące dane

Brak sensora aktualnej ceny lub podstawowego pomiaru instalacji może uruchomić `SAFE MODE`. Brak opcjonalnej prognozy PV nie zatrzymuje integracji, ale ogranicza dokładność planowania.

Jeżeli manager nie reaguje na zmianę progu sprzedaży, należy sprawdzić:

- czy włączony jest **Tryb handlu baterią**,
- czy wskazany sensor pokazuje aktualną cenę sprzedaży w `PLN/kWh`,
- czy SOC jest wyższy od wyznaczonego celu rozładowania,
- czy minimalny przewidywany zysk został osiągnięty,
- czy manager nie działa w `SAFE MODE` albo ochronie awaryjnego SOC.

## Aktualizacje

Nowe wersje są publikowane automatycznie jako wydania GitHub i pobierane przez HACS. Po aktualizacji integracji wymagane jest ponowne uruchomienie Home Assistant.

Przed restartem zalecane jest wykonanie:

```bash
ha core check
```

## Testy strategii

Repozytorium zawiera testy zachowania, które uruchamiają planer cenowy i sterownik Deye na symulowanych encjach Home Assistanta. Scenariusze obejmują między innymi 48 godzin pracy magazynu, pompę ciepła uruchamianą o 03:00, ceny szczytowe, zmienną produkcję PV, pełny magazyn i Time of Use.

```bash
python3 -m unittest discover -s tests -v
```

## Powiązane projekty

- [HomeOn Energy Card](https://github.com/maleikap/homeon-energy-card)
- [Zgłoszenia problemów](https://github.com/maleikap/homeon-energy-manager/issues)
- [Historia zmian](CHANGELOG.md)

## Wsparcie projektu

<div align="center">
  <h3>HomeOn rozwija się dzięki użytkownikom</h3>
  <p>
    Jeżeli HomeOn pomaga lepiej wykorzystywać energię, ograniczać koszty i zarządzać magazynem,<br>
    możesz wesprzeć dalszy rozwój, testy oraz utrzymanie projektu.
  </p>
  <p>
    <a href="https://buycoffee.to/homeon">
      <img src="https://img.shields.io/badge/BuyCoffee-Wesprzyj%20HomeOn-F6C344?style=for-the-badge&logo=buymeacoffee&logoColor=000000" alt="Wesprzyj HomeOn przez BuyCoffee">
    </a>
  </p>
  <p><strong>Dziękuję za każde wsparcie projektu.</strong></p>
</div>

## Licencja

HomeOn Energy Manager jest oprogramowaniem własnościowym udostępnionym publicznie do wglądu i dozwolonego użycia. Kod nie jest projektem open source. Kopiowanie, modyfikowanie, redystrybucja, sprzedaż, tworzenie wersji pochodnych lub wykorzystywanie go w innym produkcie bez wcześniejszej pisemnej zgody właściciela jest zabronione. Szczegóły znajdują się w pliku [LICENSE](LICENSE).


### Zakończenie sprzedaży baterii

Po osiągnięciu docelowego SOC manager ustawia `Zero Export To CT`, wyłącza wymuszony eksport i ustawia limit eksportu na 0 W. Dzięki temu Deye nie pozostaje w `Export First` po zakończeniu okna sprzedaży. Bateria może nadal obsługiwać dom zgodnie z bezpiecznym limitem rozładowania, ale nie jest dalej wymuszenie sprzedawana do sieci.


### Eksport PV po zakończeniu ładowania

Po zakończeniu wybranych najgorszych godzin dodatnia cena sprzedaży uruchamia `PV_PRICE_EXPORT` dla bieżącej nadwyżki PV. Dotyczy to również bardzo niskiej dodatniej ceny, np. 0,05 PLN/kWh. Manager nie ogranicza wtedy produkcji paneli i nie wymusza dodatkowej sprzedaży z baterii. Cena równa zero lub ujemna nadal blokuje eksport.
