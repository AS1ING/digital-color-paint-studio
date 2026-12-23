# DCPS 2.3.3 — публикация двух редакций

**GitHub:** исходники и два установочных ZIP; основная версия с SAM 3. **Blender Extensions:** только Standalone, без внешнего Python и SAM 3; заявка на модерацию, не гарантированное принятие. Пункт 5.2 Terms of Service запрещает зависимость от отдельно загружаемых компонентов даже для опциональных функций. Не рекламировать функцию SAM 3 в карточке Standalone. https://extensions.blender.org/terms-of-service/

## Пакет подготовлен как релиз-кандидат, не отправлен на модерацию

### Что требуется от владельца проекта до публичного открытия

- [ ] Подтвердить имя автора и всех правообладателей кода. В предыдущей ветке как автор указан Александр Синягин. Если друг или другой разработчик внёс код, согласовать кредит и условия GPL-3.0-or-later. Уточнить происхождение TriangleSelector codec (ссылка в paint_import.py) и указать необходимые кредиты PRUSA/Orca и лицензии, если заимствован код.
- [ ] Проверить, что состав исходников действительно принадлежит вам или распространяется на совместимых условиях. Название «Digital Color Paint Studio» и знак АСЪ используются по выбранной концепции; проверка товарных знаков отдельно.
- [ ] Выполнить ручную матрицу TESTING.md. Тесты в Blender 4.3.2 Linux подтверждают только фоновые сценарии. Windows 5.3.1, GUI Undo/Esc, OrcaSlicer 2.5.4, Snapmaker Orca и реальная печать не проверены в этом окружении.
- [ ] Уже подготовлен оригинальный демонстрационный рендер docs/demo.png (не скриншот и не фото печати). Снять скриншоты реального интерфейса: общая палитра и сегментация; кисть/лассо с ровной границей; объёмная маска с итогом. Не брать изображения функций, которых нет в этой сборке.
- [ ] Проверить реальный английский и русский интерфейс в Blender на Windows; основные элементы и подсказки переведены, отдельные системные меню и редкие сообщения могут зависеть от языка Blender.

### 1. GitHub

1. Войдите в github.com и откройте https://github.com/new . Рекомендуемое имя репозитория: `digital-color-paint-studio` (владелец — ваш личный аккаунт или организация АСЪ). Description: “Paint and segment meshes for multicolor 3D printing.” Для проверки можно начать с Private, затем сделать Public после выполнения условий выше.
2. Создайте пустой репозиторий без автоматического README, LICENSE и .gitignore. Распакуйте отдельный архив исходников. Не загружайте ZIP расширения как единственный исходник.
3. В GitHub Desktop добавьте папку как локальный репозиторий, выполните первый commit и Publish repository. Или в терминале в папке с README:
   ```sh
   git init
   git add .
   git commit -m "Prepare Digital Color Paint Studio 2.3.3 public candidate"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/digital-color-paint-studio.git
   git push -u origin main
   ```
   Замените YOUR_USERNAME своим настоящим логином. Для commit используйте свой Git name/email, при необходимости GitHub noreply.
4. После проверки авторства и ручных тестов добавьте в blender_manifest.toml строку website с фактическим URL репозитория, пересоберите через scripts/build.py (или используйте проверенный архив кандидата без URL). Если меняется код, выпустите новый номер релиза.
5. Releases → Draft a new release → tag `v2.3.3`, title `Digital Color Paint Studio 2.3.3 – Public beta`. Скопируйте CHANGELOG.md, приложите оба альтернативных установочных ZIP и SHA-256. Отметьте предварительный релиз (pre-release) до завершения ручной проверки.
6. После открытия репозитория проверьте Actions → Build and test extension: подготовлен шаблон CI, но на GitHub он ещё не запускался. Включите Issues и, при желании, Discussions. Topics: blender-addon, 3d-printing, mesh-processing, 3mf, open-source, multimaterial. Ссылку на спонсорство добавьте только после настройки реальной страницы GitHub Sponsors/другой платформы, вне Blender UI.

### 2. Blender Extensions

1. Прочтите актуальные правила: https://extensions.blender.org/terms-of-service/ и https://extensions.blender.org/about/ .
2. Зарегистрируйтесь/войдите через Blender ID. В каталоге выберите Upload your Extension. Загрузите только DCPS_2.3.3_Standalone.zip, не архив с SAM 3 и не исходный архив GitHub.
3. Скопируйте текст из EXTENSIONS_LISTING_EN.md. Укажите фактический URL репозитория и способ поддержки. При необходимости добавьте скриншоты и сопроводительное объяснение ограничений; не заявляйте официальное партнёрство.
4. GPL-3.0-or-later для кода, CC0 для ресурсов, распространяемых внутри пакета; манифест должен содержать правообладателей. Полные частные шаблоны слайсера и внешний SAM 3 не входят в пакет. Ссылки на поддержку допустимы в описании на сайте, но не внутри интерфейса Blender.
5. Отправьте на проверку. Модерация может запросить дополнительные изменения; проверка manifest ZIP валидатором не равна одобрению каталога.

### 3. Сборка и тестирование

```sh
python scripts/build.py --blender blender
python scripts/test.py --blender blender
```
На Windows можно указать полный путь к blender.exe. Скрипту сборки нужен обычный Python 3.11+ (tomllib); само дополнение использует встроенный Python Blender. Результат в dist/. Для текущего кандидата ZIP уже собран.

### 4. Рекомендованная открытая модель
Две бесплатные редакции, общий идентификатор расширения, открытый исходный код. Личная авторская подпись АСЪ / Alexander Sinyagin в README и сообществе, помощь через issues и discussions, спонсорство и донаты вне UI. Локальная SAM 3 доступна в GitHub-редакции; пользователь самостоятельно получает веса и принимает их лицензию. Не смешивайте публичную сборку с личными профилями печати и коммерческими предложениями внутри аддона.

### Официальные источники
- Blender Extensions ToS: https://extensions.blender.org/terms-of-service/
- Blender Extensions overview: https://extensions.blender.org/about/
- Developer guidelines: https://developer.blender.org/docs/handbook/addons/guidelines/
- GitHub repository quickstart: https://docs.github.com/en/repositories/creating-and-managing-repositories/quickstart-for-repositories
- GitHub releases: https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository
- GitHub licensing: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository

Проверено 21.12.2026. Сведения о происхождении требуют подтверждения владельцем, это не юридическое заключение.
