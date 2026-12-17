# templates/

`monthly.docx` here was built on Dec 17, 2026 from the October 2026 report
(`python -m fda_status make-template --from <that report>`): its title page,
logo, table of contents and page headers, with the chapters replaced by
`{{ body }}` and the month by `{{ report_month }}`. If the program office
sends its own template, put it here instead, prepared as below.

`monthly.docx` is a copy of the official SCAIL monthly status report,
so headers, fonts, numbering and logos stay exactly as the program office
expects. Until it is here, `python -m fda_status render` uses a plain stand-in
and says `"template": "stand-in"`.

Prepare the official file once:

1. Delete the chapters (everything from "Program Update" to the end of the
   last delivery team) and put one paragraph in their place that holds only
   `{{ body }}`. The generated chapters go there, in the file's own Heading 1,
   Heading 2, Heading 3, List Bullet and Normal styles.
2. Replace the month wherever it appears (title page, header, footer) with
   `{{ report_month }}` ("November 2026"). `{{ report_date }}` gives the render
   date ("December 17, 2026") and `{{ month }}` gives "2026-11".
3. Save it here as `monthly.docx` and run the tests.

Whether there is one official template or one per project office is an open
question in the technical approach.
