# HIRE

A Frappe app for ERPNext and Frappe HR (HRMS), versions 15 and 16.

1. A candidate applies on HRMS's job application page.
2. The app scores the applicant against the skills and criteria on the Job Opening. The Job Applicant list is sorted by that score.
3. Shortlisted applicants are emailed a personal exam link.
4. The candidate takes a timed exam with single choice, multiple choice and written questions. It starts only with the camera and microphone on.
5. The app marks the exam and writes the result to the Job Applicant. The Applicant Ranking report ranks everyone.

## Install

Put the `hire` folder in a Git repository of your own, then on the server:

```bash
cd ~/frappe-bench
bench get-app <your repository URL>
bench --site <your-site> install-app hire
bench --site <your-site> migrate
bench restart
```

You also need:

- **HTTPS.** Browsers give a web page the camera and microphone only over https (or on localhost).
- **An outgoing Email Account**, or exam links must be copied by hand.
- **Resume uploads from the public form.** Frappe blocks file uploads by visitors until you tick *Allow Guests to Upload Files* in **System Settings > Files**. Without it, applicants can still apply and are scored on the skills they type.
- **The scheduler turned on** (`bench --site <your-site> enable-scheduler`). It closes exams whose time ran out and deletes old camera photos.

If nginx or a proxy in front of the site sends a `Permissions-Policy` header, it must allow `camera=(self)`, `microphone=(self)` and `fullscreen=(self)`.

## Set up a job

1. **Exam Question**: write the questions. For written questions, add expected keywords, one per line, with `|` between alternatives.
2. **Exam**: pick the questions, duration, pass percentage and violation limit.
3. **Job Opening > Screening and Exam**: tick *Screen Applicants Automatically*, add the skills, set the shortlist score and choose the exam.

Changed the criteria later? Use **Screening > Screen All Applicants Again** on the Job Opening.

## Screening

Skills are looked for in the Key Skills answer, and in the text of a PDF, Word (.docx) or plain text resume. The score is the weighted share of skills, experience and qualification; criteria left empty are ignored.

| Status | Meaning |
|---|---|
| Shortlisted | Reached the shortlist score and has every must-have skill |
| Below Criteria | Did not. Nothing is sent to the applicant and the application stays open |
| Needs Review | No skills given and the resume could not be read, for example a scan |

*Why This Score* on the applicant lists what matched. *HR Decision* overrides the status, and choosing Shortlist sends the exam link.

## Results

- Choice questions are marked at once. Multiple choice needs the exact set of correct options.
- Written answers get suggested marks from the keywords. By default HR checks them on the Exam Attempt and presses **Finalise Result**. To skip that, set *Descriptive Answers* on the Exam to *Automatic from keywords*. Keyword marking cannot judge whether an answer makes sense.

## What proctoring does and does not do

| Rule | What happens |
|---|---|
| Camera and microphone off or refused | The exam does not start. If either stops during the exam, the questions are hidden until it is back |
| Tab, window or app switched, or full screen left | The questions are hidden, the event is recorded and a violation is counted. After the allowed number, the exam is submitted |
| Right-click, copy, paste, print, developer shortcuts | Blocked and recorded |
| Ctrl+T, Alt+Tab and similar | Captured in full screen by Chrome and Edge where the operating system allows it |
| Camera | A photo at the start and at a set interval, visible only to HR |
| Microphone | Must stay on. Steady sound is recorded as an event. **No audio is saved** |

**No website can fully stop a person from leaving a browser tab**; browsers do not allow it. This app detects it and acts on it. It cannot see a second phone or a person off camera, and a technically skilled candidate can fake browser events. For a real lock on the computer, have candidates open the same link in Safe Exam Browser, or hold the exam at your office.

## Privacy

The candidate must agree to the consent text before starting, and the time is stored. Edit the text, and the number of days camera photos are kept (90 by default), in **HIRE Settings**. Have the text checked against the law that applies to you, such as India's DPDP Act. Deleting a Job Applicant deletes the exam attempts and photos too.

## If something goes wrong

- **Candidate's computer crashed:** open the Exam Attempt, press **Allow Resume** and add minutes if fair. The same link works again.
- **Link lost or expired:** press **Email New Link** or **Copy New Link**. The earlier link stops working.
- **Extra time for a disability:** set *Extra Time* on the Exam Attempt before the start.

## Tests

```bash
bench --site <test-site> set-config allow_tests true
bench --site <test-site> run-tests --app hire
```
