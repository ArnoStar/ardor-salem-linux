# Клавиатура ARDOR GAMING Salem в Linux — `salemctl`

**[English version](README.md)**

Для клавиатуры ARDOR GAMING Salem (та, что с маленьким экраном) есть только программа для Windows.
`salemctl` — небольшая консольная утилита, которая умеет то же самое в Linux:
эффекты подсветки, цвет каждой клавиши, переназначение клавиш, таймер сна, блокировка клавиши Windows,
часы на экране и картинки/GIF на экране 160×96.

Утилита общается с клавиатурой напрямую по USB HID: не нужны ни Wine, ни драйвер, ни Windows.
Протокол восстановлен по официальной программе (подробности в [PROTOCOL.md](PROTOCOL.md), на английском).

### Это моя клавиатура?

```
$ lsusb | grep -i salem
Bus 003 Device 005: ID 320f:5055 Telink ARDOR_Salem
```

Если видите `320f:5055 Telink ARDOR_Salem` — да. Если ваша клавиатура ARDOR показывает другой ID,
автоматически она не найдётся. Пожалуйста, [создайте issue](../../issues) и приложите строку из `lsusb`.

## Установка

Нужен Python 3.8+ и Pillow (только для команды `screen`).

**Вариант А — через pipx:**
```sh
pipx install git+https://github.com/ArnoStar/ardor-salem-linux
sudo curl -o /etc/udev/rules.d/70-ardor-salem.rules \
  https://raw.githubusercontent.com/ArnoStar/ardor-salem-linux/main/70-ardor-salem.rules
sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=hidraw --action=change
```

**Вариант Б — из клона репозитория:**
```sh
git clone https://github.com/ArnoStar/ardor-salem-linux && cd ardor-salem-linux
./install.sh        # ставит правило udev (спросит sudo) и ~/.local/bin/salemctl
```

Правило udev даёт текущему пользователю доступ только к этой клавиатуре, поэтому запускать
`salemctl` от root не нужно.

## Использование

```sh
salemctl info                                  # текущие настройки

# подсветка: -m эффект, -b яркость 0-4, -s скорость 0-4, -c цвет, --colorful радуга
salemctl light -m breath -c ff0080
salemctl light -m spectrum --colorful -b 2 -s 4

# таймер сна (1/3/5/30 минут или never) и блокировка клавиши Windows
salemctl set --sleep 5 --win-lock on

# переназначение клавиш — сохраняется в самой клавиатуре и работает везде
salemctl keys                                  # список клавиш и их текущие действия
salemctl remap capslock=lctrl insert=printscreen
salemctl remap pageup=ctrl+c lang1=none        # сочетания и отключение тоже работают
salemctl remap capslock=default                # вернуть одну клавишу
salemctl remap --reset                         # вернуть всё как с завода

# цвет каждой клавиши (переключает подсветку в режим «custom»)
salemctl keycolor all=101010 w=ff0000 a=ff0000 s=ff0000 d=ff0000

# экран: картинка или GIF, до 8 кадров
salemctl screen cat.gif
salemctl screen photo.jpg --fit contain --background 000000
salemctl screen --builtin 2                    # вернуть встроенный режим экрана

salemctl clock                                 # выставить часы на экране по времени ПК
```

Эффекты: `corrugated cloud serpentine spectrum breath static reaction ripples traverse stars
flowers roll wave cartoon rain scan surmount speed custom`.

Все параметры — `salemctl <команда> --help`.

## Что проверено

| Функция | Статус |
|---|---|
| Чтение настроек, раскладки, карты светодиодов | ✅ проверено на клавиатуре |
| Запись настроек (часы, сон, эффекты) | ✅ проверено на клавиатуре |
| Переназначение клавиш (запись + проверка чтением) | ✅ проверено на клавиатуре |
| Картинки и GIF на экране | ✅ проверено на клавиатуре |
| Цвет каждой клавиши (`keycolor`) | ⚠️ сделано по коду официальной программы, на клавиатуре ещё не подтверждено — напишите, работает ли |
| Радиоприёмник 2.4 ГГц (`--wireless`) | ⚠️ не проверено |
| Макросы, слой Fn, эффекты по звуку / захвату экрана | ❌ не реализовано |

## Полезно знать

- **На экран помещается максимум 8 кадров** — то же ограничение в официальной программе, судя по всему,
  больше памяти клавиатура не выделяет. Длинные GIF прореживаются до 8 кадров, а время кадра
  увеличивается, чтобы длительность анимации сохранилась. Загрузка заменяет то, что было в
  пользовательском слоте экрана, считать его обратно нельзя.
- **GIF с прозрачным фоном** рисуются на белом. Другой цвет — `--background RRGGBB`.
- **Исходная раскладка сохраняется** в `~/.config/salemctl/keymap-backup.bin` перед первым
  переназначением, а `salemctl remap --reset` возвращает заводскую. Клавишу Fn без `--force` переназначить нельзя.
- Любое изменение настроек заодно выставляет часы клавиатуры — так же делает официальная программа.
- `-v` печатает сырые USB-пакеты — пригодится для отчёта об ошибке.

## Если что-то не так

| Сообщение | Что делать |
|---|---|
| `not found` | Подключите клавиатуру кабелем, проверьте, что `lsusb` показывает `320f:5055`. |
| `no permission for /dev/hidrawN` | Установите правило udev (см. «Установка») и переподключите клавиатуру. |
| `no reply to command …` | Если клавиатура через радиоприёмник — добавьте `--wireless`; иначе попробуйте другой USB-порт. |

## Как помочь

Отчёты об ошибках и подтверждения очень пригодятся — особенно про `keycolor`, радиоприёмник, что делают
значения `--direction` в разных эффектах и про другие клавиатуры ARDOR/Eevision. Приложите вывод
`salemctl info --raw`, а если что-то упало — `salemctl -v <команда>`.

## Отказ от ответственности

Неофициальный проект, никак не связан с ARDOR GAMING, DNS или Eevision. Утилита пишет в память
клавиатуры так же, как официальная программа, но используете вы её на свой риск. Лицензия MIT.
