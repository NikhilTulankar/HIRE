# HIRE

A Frappe app for ERPNext and Frappe HR (HRMS), versions 15 and 16.

1. A candidate applies on HRMS's job application page.
2. The app scores the applicant against the skills and criteria on the Job Opening. The Job Applicant list is sorted by that score.
3. Shortlisted applicants are emailed a personal exam link.
4. The candidate takes a timed exam with single choice, multiple choice, written and coding questions. It starts only with the camera and microphone on.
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

## Random question sets

On the **Exam**, set *Question Selection* to *Random from question bank* and say how many questions to pick for each skill, type and difficulty. Every paper has the same number of questions and marks. *Small bank* means the bank has fewer than four times the questions you pick, so papers will overlap a lot. **Preview Sample Papers** shows two examples.

## Import questions from Excel

Open **Import Questions**, download the template, fill it in and upload it. Every row is checked first, and only correct rows are imported. Up to 1,000 rows and 5 MB at a time. Coding questions are added on the Exam Question form.

## Coding questions

Candidates write a complete program that reads the input and prints the answer, in Python, JavaScript, Java or C++. Marks come from the test cases passed; keep some hidden. Hidden tests run in the background after the exam is submitted.

The code runs on another service. Choose one:

### Option 1: OnlineCompiler.io (no server needed)

[OnlineCompiler.io](https://onlinecompiler.io) accepts Piston's requests. In December 2026 its free plan allowed commercial use, 50,000 runs a month and 60 runs a minute. Each test case is one run.

1. Sign up there and copy your API key.
2. In **HIRE Settings**, set *Code Runner Address* to `https://api.onlinecompiler.io/api/v2/piston`, paste the key into *Access Key*, save, and press **Test Code Runner**.
3. Say in the consent text that code is processed by this company. Candidates' code and all test cases are sent to it; names and emails are not.

The free plan promises no uptime. HIRE waits and retries when the limit per minute is reached, but many candidates submitting together will be marked slowly. It uses its own memory limit of 512 MB.

### Option 2: your own Piston server

[Piston](https://github.com/engineer-man/piston) is a free code runner that you host. **Use a separate Linux server or virtual machine for it.** Never install it on the ERPNext server, because it runs code written by strangers.

On that other server, with Docker and cgroup v2:

```bash
docker run --privileged -v $PWD/piston:/piston -dit --restart unless-stopped \
  -p 2000:2000 --name piston_api ghcr.io/engineer-man/piston

for p in '"python","version":"3.12.0"' '"node","version":"20.11.1"' '"java","version":"15.0.2"' '"gcc","version":"10.2.0"'; do
  curl -X POST http://localhost:2000/api/v2/packages -H 'Content-Type: application/json' -d "{\"language\":$p}"
done
```

1. In its firewall, allow port 2000 **only** from your ERPNext server. Piston has no password of its own. Docker can bypass `ufw`, so use your cloud provider's firewall or check from another computer that the port is closed.
2. In **HIRE Settings**, enter the address, such as `http://10.0.0.5:2000`, and press **Test Code Runner**.
3. On each coding question, press **Test Model Solutions** before using it.

Piston stops programs after 3 seconds unless you raise `PISTON_RUN_TIMEOUT`, so keep *Time Limit* at 3 or less by default. If the runner is down when an exam is submitted, nobody is failed: the attempt goes to *Pending Review*, and **Mark Code Again** retries it.

## Hiring Dashboard

Shows applicants at each stage, exam scores, results by job, and the questions most people get wrong (once a question has five answers). *Hired* counts Job Applicants whose status is Accepted.

## Screening

Skills are looked for in the Key Skills answer, and in the text of a PDF, Word (.docx) or plain text resume. The score is the weighted share of skills, experience and qualification; criteria left empty are ignored.

| Status | Meaning |
|---|---|
| Shortlisted | Reached the shortlist score and has every must-have skill |
| Below Criteria | Did not. Nothing is sent to the applicant and the application stays open |
| Needs Review | No skills given and the resume could not be read, for example a scan |

*Why This Score* on the applicant lists what matched. *HR Decision* overrides the status, and choosing Shortlist sends the exam link.

## Emails to candidates

Write the invitation and result emails in **HIRE Settings > Candidate Emails**. The saved subject and message are what candidates receive, with placeholders such as `{{ name }}` and `{{ exam }}` filled in for each one. The invitation must contain `{{ button }}` or `{{ link }}`. Use **Preview** and **Send Test Email** before real invitations go out. *Send From* chooses the Email Account.

A change applies to emails sent after you save it. Emails already sent stay as they were.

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

### Stronger checks for candidates at home

Each is a setting on the **Exam**, off by default. Candidates need Chrome or Edge on a laptop or desktop.

| Setting | What it does |
|---|---|
| Record the Candidate's Screen | The exam starts only after the candidate shares the whole screen. HR sees pictures of it at the start, at the set interval and whenever the candidate leaves the exam. If sharing stops, the questions are hidden and a violation is counted |
| Show Candidate's Name Across the Questions | Name, email and time, faintly, over every question |
| Do Not Allow a Second Screen | The exam does not start, or is hidden, while a second screen is connected |
| One Question at a Time | Each question has its own time limit, and there is no going back. The server enforces this |
| Show Camera to Candidate During Exam | Off by default: the camera and microphone work in the background. The candidate still allows them and agrees before starting, and the browser shows its own recording sign |

These make outside help harder and easier to notice. **They cannot stop someone from sharing the screen** through Google Meet or another app, and a technically skilled candidate can fake them. For that, install Safe Exam Browser on computers you control.

Screen pictures can show private things. HIRE adds a sentence about them to the consent text, keeps them private to HR, and deletes them with the camera photos. They take far more space than camera photos, often 5 to 20 MB for each candidate, so do not make the interval too short.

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
