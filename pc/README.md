# تحميل المحاضرات على الجهاز

برنامج صغير بيشتغل مخفي على ويندوز كل ربع ساعة، **لما الجهاز يكون على واي فاي بس**:

- بيحمّل محاضرات المحاضر بتاعك، وأي قسم اسمه Mentors / المنتور / English / الإنجليزي، على `D:\Course`.
- بيرتّب الفولدرات بنفس أسماء فولدرات الدرايف، ولو عندك فولدر بنفس الاسم (من غير ما يفرق كابيتال وسمول) بيحط جواه.
- أي ملف موجود عندك بنفس الاسم والحجم في أي مكان جوه `D:\Course` مش بيتحمّل تاني.
- جنب كل محاضرة بيحط **البريف**، وبيعمل جواها فولدر اسمه **الفرق** فيه ملف الفرق (اللي المحاضرين التانيين قالوه ومتقالش فيها، والعكس).
- بعد كل تحميل بيبعتلك على تيليجرام: اتحمّل إيه بالظبط، وفين، وملخص الفرق، والملفين.

## التشغيل (مرة واحدة)

1. افتح **PowerShell** من قايمة ابدأ.
2. الصق الأمر ده واضغط Enter:

```
iwr -useb https://raw.githubusercontent.com/Ahmed387/route-lectures-tool/main/pc/install.ps1 -OutFile $env:TEMP\rlt.ps1; powershell -ExecutionPolicy Bypass -File $env:TEMP\rlt.ps1
```

3. هيسألك على 3 حاجات، انسخهم من Apps Script ← Project Settings ← Script properties:
   `WEBAPP_URL` و`PIPELINE_SECRET` و`TELEGRAM_BOT_TOKEN`. فولدر التحميل اضغط Enter يبقى `D:\Course`.
4. لما يكتب `Done` اقفل الشباك. من بعدها مفيش أي شباك هيظهر.

## لو عاوز توقفه

```
Unregister-ScheduledTask -TaskName RouteLecturesSync -Confirm:$false
```

السجل بتاعه (من غير أسماء محاضرات) في `%LOCALAPPDATA%\RouteLectures\sync.log`.
