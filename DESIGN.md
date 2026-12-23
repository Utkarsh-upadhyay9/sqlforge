# SQLforge design

One screen and one picture. Ask on the left; on the right, a print of up to five machine parts, one per SQL draft (the demo database is a tool shop). **When the parts' holes line up, you read the answer through the hole; a draft that disagrees lies off to the side.** The same print shows the worked example first, then three loose parts while drafts are written, then the real vote. Parts 4 and 5 appear only when those drafts were needed.

## Look
- **Colour:** pale stock `#f4f6f3`, ink `#1d1f17`, green `#08704a` for the button and the selected tab. All other colour belongs to the parts: pink blade, yellow gear, green strip, blue nut, orange washer. A draft keeps its part everywhere. Red `#b3210f` means failure.
- **Print:** `app/static/art/parts.svg`, placed with SVG transforms and mixed with `mix-blend-mode: multiply`. No image files.
- **Type:** Familjen Grotesk, and Courier Prime only for SQL, columns and stored values. Self-hosted, open-licensed.

## Layout
- Once a question is asked, the introduction steps aside so the answer sits right under the form.
- A single answer puts its rows beside the vote and the SQL. A comparison puts the two answers side by side.
- Tables stay folded until asked for. On phones, suggestions and tables move below the answer.
- Nothing moves until someone asks. Reduced motion skips the turning.

## Rules
- Before adding anything, ask whether someone needs it to ask a question or judge an answer.
- No accuracy, speed or cost figure until the evaluation has produced it.
- Label the example as a worked example; never say Claude wrote it.
- Say that agreement is not proof, and say in the form what is sent to Claude.
- The Content-Security-Policy allows only the site's own files: no inline scripts or styles, no `data:` images, no outside fonts.
- Check 641x780 as well as phone and desktop: the app's own browser pane is that size.
