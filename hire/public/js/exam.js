/* Candidate exam page. The server enforces time, marks and the violation limit. */
(() => {
	"use strict";
	const $ = (id) => document.getElementById(id);
	const API = "/api/method/hire.api.";
	const token = location.hash.slice(1);
	const store = "ha-session-" + token.slice(0, 12);
	const state = { stream: null, running: false, asking: false, current: 0, questions: [], pending: new Map(), covered: "", position: 0, total: 0, screen: null };
	let info, audio, deadline, flushTimer, flushing = false, lockedOut = false;

	const remember = (value) => {
		try {
			if (value === undefined) return sessionStorage.getItem(store);
			value === null ? sessionStorage.removeItem(store) : sessionStorage.setItem(store, value);
		} catch (e) { /* private mode: the exam still works, only reload-resume is lost */ }
		return null;
	};
	let session = remember();

	/* Which questions were opened or marked. Only a help for the candidate: it stays in this tab and never affects marks. */
	const notes = { opened: new Set(), marked: new Set() };
	try {
		const old = JSON.parse(sessionStorage.getItem(store + "-notes")) || {};
		for (const k in notes) notes[k] = new Set(old[k]);
	} catch (e) { /* start with none */ }
	const keepNotes = () => {
		try {
			sessionStorage.setItem(store + "-notes", JSON.stringify({ opened: [...notes.opened], marked: [...notes.marked] }));
		} catch (e) { /* private mode */ }
	};
	const rule = (name) => !!info?.rules?.[name];

	async function call(method, body = {}, keepalive = false) {
		const res = await fetch(API + method, {
			method: "POST",
			keepalive,
			headers: { "Content-Type": "application/json", Accept: "application/json", "X-Frappe-CSRF-Token": document.body.dataset.csrf },
			body: JSON.stringify({ token, ...body }),
		});
		const data = await res.json().catch(() => ({}));
		if (res.ok) return data.message;
		let text = "";
		try { text = JSON.parse(JSON.parse(data._server_messages)[0]).message; } catch (e) { /* no message sent */ }
		const box = document.createElement("div");
		box.innerHTML = text;
		const err = new Error(box.textContent || "Something went wrong. Please try again.");
		err.status = res.status;
		throw err;
	}

	function message(title, body) {
		for (const id of ["intro", "exam", "cover"]) $(id).hidden = true;
		$("message").hidden = false;
		$("message-title").textContent = title;
		$("message-body").textContent = body;
	}

	/* ---------- before the exam ---------- */

	async function boot() {
		if (window.top !== window) return message("Open the exam in its own tab", "This page does not work inside another website.");
		if (!token) return message("Exam link is incomplete", "Please open the full link from your email.");
		try {
			info = await call("get_info");
		} catch (e) {
			return message("This link does not work", e.message);
		}
		if (info.closed) return ended(info);
		if (info.status === "Expired") return message("This link has expired", "Please contact the recruiter if you still want to take the exam.");
		if (info.status === "Cancelled") return message("This exam was cancelled", "Please contact the recruiter if you have a question.");

		$("hello").textContent = "Hello " + info.name;
		$("exam-title").textContent = info.exam;
		$("facts").textContent = `${info.questions} questions, ${info.minutes} minutes` + (info.status === "In Progress" ? ". Your exam has already started and the clock is running." : "");
		$("instructions").innerHTML = info.instructions || "";
		$("consent-text").textContent = info.consent_text || "I agree to the use of my camera and microphone during this exam.";
		const limit = info.max_violations;
		const rules = [
			rule("one_by_one") && "Questions come one at a time. You cannot go back to an earlier question.",
			"The exam runs in full screen. Do not switch to another tab, window or app.",
			info.auto_submit
				? `Leaving the exam screen or turning off the camera or microphone counts as a violation. ${limit ? `You may have ${limit}; the next one submits your exam.` : "The first one submits your exam."}`
				: "Leaving the exam screen or turning off the camera or microphone is recorded for the recruiter.",
			rule("screen") && "Your whole screen must stay shared. Stopping it counts as a violation.",
			rule("one_screen") && "Use only one screen. Disconnect any second monitor or projector.",
			"Right-click, copy, paste and developer shortcuts are turned off.",
			"Answers save as you go. The exam is submitted when time runs out.",
			"Close other apps and mute notifications before you start.",
		];
		for (const r of rules.filter(Boolean)) $("rules").appendChild(document.createElement("li")).textContent = r;
		if (info.status === "In Progress") $("start").textContent = "Continue exam";
		$("screen-step").hidden = !rule("screen");
		$("camera").classList.toggle("unseen", !rule("show_camera"));
		// One at a time and no camera box: nothing is left to show beside the question.
		$("layout").classList.toggle("solo", rule("one_by_one") && !rule("show_camera"));
		$("intro").hidden = false;

		if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
			$("allow").disabled = true;
			$("device-error").textContent = "This browser cannot use the camera here. Open the link in Chrome or Edge, with an address that starts with https.";
		} else if (!document.documentElement.requestFullscreen) {
			$("allow").disabled = true;
			$("device-error").textContent = "This device does not support full screen. Please use a laptop or desktop computer.";
		} else if ((rule("screen") && !navigator.mediaDevices.getDisplayMedia) || (rule("one_screen") && window.screen.isExtended === undefined)) {
			$("allow").disabled = $("share").disabled = true;
			$("device-error").textContent = "This exam needs Chrome or Edge on a laptop or desktop. Please open the link there.";
		}
	}

	const live = (kind) => {
		const track = state.stream?.getTracks().find((t) => t.kind === kind);
		return !!track && track.readyState === "live" && track.enabled && !track.muted;
	};
	const devicesReady = () => live("video") && live("audio");

	const screenLive = () => state.screen?.getVideoTracks()[0]?.readyState === "live";
	const ready = () => devicesReady() && (!rule("screen") || screenLive());

	function oneScreen() {
		if (rule("one_screen") && window.screen.isExtended) throw new Error("A second screen is connected. Disconnect it, or turn off screen mirroring and projecting, then try again.");
	}

	async function openScreen() {
		closeScreen();
		let stream;
		try {
			stream = await navigator.mediaDevices.getDisplayMedia({
				video: { displaySurface: "monitor", frameRate: 5 },
				audio: false,
				monitorTypeSurfaces: "include",
				selfBrowserSurface: "exclude",
				surfaceSwitching: "exclude",
			});
		} catch (e) {
			showDevices();
			throw new Error(e.name === "NotAllowedError" ? "Your screen is not shared. Press the button, choose Entire Screen, then Share. On a Mac, also allow this browser under System Settings, Privacy and Security, Screen Recording." : "Your screen could not be shared. Try again.");
		}
		const track = stream.getVideoTracks()[0];
		if (track.getSettings().displaySurface !== "monitor") {
			track.stop();
			showDevices();
			throw new Error("You shared a window or a tab. Choose Entire Screen instead. This works in Chrome and Edge.");
		}
		state.screen = stream;
		track.onended = () => { showDevices(); if (state.running) deviceLost("screen"); };
		showDevices();
	}

	function closeScreen() {
		state.screen?.getTracks().forEach((t) => { t.onended = null; t.stop(); });
		state.screen = null;
	}

	/* ImageCapture also works while this tab is hidden, when a video element would stand still. */
	async function screenPhoto() {
		if (!screenLive()) return "";
		const track = state.screen.getVideoTracks()[0];
		let frame;
		if (window.ImageCapture) frame = await new ImageCapture(track).grabFrame();
		else {
			frame = Object.assign(document.createElement("video"), { srcObject: new MediaStream([track]), muted: true });
			await frame.play();
		}
		const w = frame.videoWidth || frame.width, h = frame.videoHeight || frame.height;
		const scale = Math.min(1, 1600 / Math.max(w, h));
		const canvas = document.createElement("canvas");
		canvas.width = Math.round(w * scale);
		canvas.height = Math.round(h * scale);
		canvas.getContext("2d").drawImage(frame, 0, 0, canvas.width, canvas.height);
		for (const quality of [0.6, 0.4, 0.2]) {
			const url = canvas.toDataURL("image/jpeg", quality);
			if (url.length < 500000) return url;
		}
		return "";
	}

	async function snapScreen() {
		if (!state.running || !rule("screen")) return;
		try {
			const picture = await screenPhoto();
			if (!picture) return;
			const r = await call("snapshot", { session, photo: picture, kind: "screen" });
			if (r.closed) ended(r);
		} catch (e) { /* the next picture will try again */ }
	}

	async function openDevices() {
		state.stream?.getTracks().forEach((t) => { t.onended = t.onmute = null; t.stop(); });
		state.stream = null;
		try {
			state.stream = await navigator.mediaDevices.getUserMedia({
				video: { width: { ideal: 640 }, height: { ideal: 480 } },
				audio: true,
			});
		} catch (e) {
			showDevices();
			const why = {
				NotAllowedError: "Camera and microphone are blocked. Allow both using the icon beside the web address, then try again.",
				NotFoundError: "No camera or microphone was found. Connect both, then try again.",
				NotReadableError: "Another app is using the camera or microphone. Close it, then try again.",
			};
			throw new Error(why[e.name] || "The camera and microphone could not be opened. Check them, then try again.");
		}
		state.opened = Date.now();
		for (const track of state.stream.getTracks()) {
			const lost = () => { showDevices(); if (state.running) deviceLost(track.kind); };
			track.onended = lost;
			track.onmute = () => setTimeout(() => track.muted && lost(), 1500);
			track.onunmute = showDevices;
		}
		for (const id of ["preview", "live"]) {
			$(id).srcObject = state.stream;
			$(id).play().catch(() => {});
		}
		watchSound();
		showDevices();
	}

	function showDevices() {
		const cam = live("video"), mic = live("audio");
		$("cam-state").dataset.ok = +cam;
		$("cam-state").textContent = cam ? "Camera is on" : "Camera not allowed yet";
		$("mic-state").dataset.ok = +mic;
		$("mic-state").textContent = mic ? "Microphone is on" : "Microphone not allowed yet";
		$("preview-note").hidden = cam;
		const shared = screenLive();
		$("screen-state").dataset.ok = +!!shared;
		$("screen-state").textContent = shared ? "Your whole screen is shared" : "Screen not shared yet";
		$("start").disabled = !(cam && mic && (shared || !rule("screen")) && $("consent").checked);
	}

	function watchSound() {
		audio?.close().catch(() => {});
		audio = new AudioContext();
		const node = audio.createAnalyser();
		audio.createMediaStreamSource(state.stream).connect(node);
		const buf = new Float32Array(node.fftSize);
		const mine = audio;
		let loud = 0, quietUntil = 0;
		const timer = setInterval(() => {
			if (audio !== mine) return clearInterval(timer);
			node.getFloatTimeDomainData(buf);
			const level = Math.sqrt(buf.reduce((s, v) => s + v * v, 0) / buf.length);
			$("meter").style.width = Math.min(100, level * 400) + "%";
			loud = level > 0.06 ? loud + 1 : Math.max(0, loud - 2);
			// About three seconds of steady sound; at most one entry a minute.
			if (loud > 15 && Date.now() > quietUntil && state.running) {
				loud = 0;
				quietUntil = Date.now() + 60000;
				report("noise");
			}
		}, 200);
	}

	function photo() {
		const video = $(state.running ? "live" : "preview");
		if (!video.videoWidth || video.readyState < 2) return null;
		const canvas = document.createElement("canvas");
		canvas.width = 480;
		canvas.height = Math.round((480 * video.videoHeight) / video.videoWidth);
		canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
		return canvas.toDataURL("image/jpeg", 0.7);
	}

	async function fullscreen() {
		if (!document.fullscreenElement) await document.documentElement.requestFullscreen({ navigationUI: "hide" });
		// Chrome and Edge: while in full screen this also captures Alt+Tab, Ctrl+T and similar keys.
		navigator.keyboard?.lock?.().catch(() => {});
	}

	async function start() {
		$("start-error").textContent = "";
		$("start").disabled = true;
		state.asking = true;
		try {
			if (!devicesReady()) throw new Error("Turn on both the camera and the microphone first.");
			if (!ready()) throw new Error("Share your whole screen first.");
			oneScreen();
			await fullscreen();
			const data = await call("start", { session, photo: photo() || "", screen: rule("screen") ? await screenPhoto() : null, consent: 1 });
			if (data.closed) return ended(data);
			session = data.session;
			remember(session);
			begin(data);
		} catch (e) {
			if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
			$("start-error").textContent = e.message;
			showDevices();
		} finally {
			state.asking = false;
		}
	}

	/* ---------- during the exam ---------- */

	function begin(data) {
		Object.assign(state, { questions: data.questions, running: true, total: data.total, position: data.position });
		$("intro").hidden = true;
		$("exam").hidden = false;
		$("bar-title").textContent = info.exam;
		if (rule("one_by_one")) {
			for (const id of ["panel", "prev", "mark"]) $(id).hidden = true;
			$("next").textContent = "Save and continue";
		} else data.questions.forEach((q, i) => {
			const b = $("numbers").appendChild(document.createElement("button"));
			b.type = "button";
			b.textContent = i + 1;
			b.onclick = () => show(i);
		});
		$("live").play().catch(() => {});
		violations(data.violations);
		sync(data.seconds_left);
		show(0);
		setInterval(tick, 500);
		if (data.snapshot_interval) setInterval(() => { snap(); snapScreen(); }, data.snapshot_interval * 1000);
		if (rule("one_screen")) setInterval(() => {
			if (window.screen.isExtended && state.running && state.covered !== "device") deviceLost("second");
		}, 2000);
		else if (window.screen.isExtended) report("extended_display");
		// Anything lost between pressing Start and now.
		if (!document.fullscreenElement) left("fullscreen_exit");
		else if (!devicesReady()) deviceLost(live("video") ? "audio" : "video");
		else if (!ready()) deviceLost("screen");
	}

	/* One question at a time. The server decides which question is open. */
	async function nextQuestion() {
		if (state.moving || !state.running) return;
		state.moving = true;
		$("next").disabled = true;
		try {
			while (flushing) await new Promise((r) => setTimeout(r, 100));
			await flush();
			if (!state.running) return;
			if (state.pending.size) throw new Error("not saved");
			const r = await call("next_question", { session, row: state.questions[0].row });
			if (r.closed) return ended(r);
			Object.assign(state, { questions: r.questions, position: r.position });
			sync(r.seconds_left);
			show(0);
			saveState("");
			$("next").disabled = true;
			await new Promise((done) => setTimeout(done, 700)); // a double click must not skip a question
		} catch (e) {
			if (e.status === 403) return lockout(e);
			saveState("No connection. Press Save and continue again.", 1);
			await new Promise((done) => setTimeout(done, 2000));
		} finally {
			state.moving = false;
			$("next").disabled = false;
		}
	}

	const starter = (q) => q.languages.find((l) => l.name === q.language)?.starter || "";
	const answered = (q) =>
		q.type === "Coding" ? !!q.answer.trim() && q.answer.trim() !== starter(q).trim()
		: q.type === "Descriptive" ? !!q.answer.trim() : q.selected.length > 0;
	const words = (s) => (s.trim() ? s.trim().split(/\s+/).length : 0);

	function show(i) {
		flush();
		state.current = i;
		const q = state.questions[i];
		$("q-title").textContent = `Question ${state.position + i + 1} of ${state.total}`;
		$("q-marks").textContent = `${q.marks} mark${q.marks === 1 ? "" : "s"}` + (q.negative_marks ? `, minus ${q.negative_marks} if wrong` : "");
		$("q-type").textContent = q.type;
		$("q-text").innerHTML = q.text; // written by HR and cleaned by Frappe
		// Long questions, and ones with code, lists or tables, read better as normal text than as a heading.
		$("q-text").classList.toggle("long", $("q-text").textContent.trim().length > 180 || !!$("q-text").querySelector("pre, ul, ol, table, img, h1, h2, h3, h4"));
		notes.opened.add(q.row);
		keepNotes();
		const box = $("q-answer");
		box.textContent = "";
		$("clear").textContent = q.type === "Coding" ? "Reset code" : "Clear answer";
		if (q.type === "Coding") {
			codeBox(q, box);
		} else if (q.type === "Descriptive") {
			const area = document.createElement("textarea");
			const count = el("div", "count muted");
			const number = count.appendChild(el("span"));
			const bar = q.word_limit && count.appendChild(el("i")).appendChild(el("i"));
			if (q.word_limit) box.append(el("p", "hint", `Write up to ${q.word_limit} words`));
			area.setAttribute("aria-label", "Your answer");
			area.spellcheck = false;
			area.autocomplete = "off";
			area.maxLength = 20000;
			area.value = q.answer;
			const tally = () => {
				const n = words(area.value);
				number.textContent = q.word_limit ? `${n} of ${q.word_limit} words` : `${n} word${n === 1 ? "" : "s"}`;
				if (bar) bar.style.width = Math.min(100, (n / q.word_limit) * 100) + "%";
			};
			area.oninput = () => {
				if (q.word_limit && words(area.value) > q.word_limit) area.value = q.answer;
				q.answer = area.value;
				tally();
				changed(q, 1200);
			};
			tally();
			box.append(area, count);
		} else {
			const many = q.type === "Multiple Choice";
			const hint = box.appendChild(document.createElement("p"));
			hint.className = "hint";
			hint.textContent = many ? "Choose every correct option" : "Choose one option";
			for (const [n, o] of q.options.entries()) {
				const label = document.createElement("label");
				label.className = "option";
				const input = document.createElement("input");
				input.type = many ? "checkbox" : "radio";
				input.name = "option";
				input.checked = q.selected.includes(o.id);
				input.onchange = () => {
					q.selected = many ? (input.checked ? [...q.selected, o.id] : q.selected.filter((x) => x !== o.id)) : [o.id];
					changed(q, 0);
				};
				label.append(input);
				if (!many) label.append(el("b", "letter", String.fromCharCode(65 + n)));
				label.append(Object.assign(document.createElement("span"), { textContent: o.text }));
				box.append(label);
			}
		}
		$("prev").disabled = i === 0;
		const last = state.position + i === state.total - 1;
		$("next").disabled = last;
		if (rule("one_by_one")) $("next").hidden = last;
		$("question").focus({ preventScroll: true });
		window.scrollTo(0, 0);
		numbers();
	}

	/* Coding questions */

	const el = (tag, cls, text) => {
		const e = document.createElement(tag);
		if (cls) e.className = cls;
		if (text !== undefined) e.textContent = text;
		return e;
	};
	const WORDS = /\b(?:def|return|if|elif|else|for|while|in|not|and|or|import|from|as|class|try|except|finally|with|lambda|pass|break|continue|None|True|False|const|let|var|function|new|public|private|static|void|int|long|double|float|char|bool|boolean|string|String|using|namespace|include|null|true|false)\b/;
	const TOKENS = {
		Python: new RegExp(`(#.*)|("(?:\\\\.|[^"\\\\\n])*"|'(?:\\\\.|[^'\\\\\n])*')|(${WORDS.source})|(\\b\\d[\\d.]*\\b)`, "g"),
		other: new RegExp(`(//.*|/\\*[^]*?\\*/)|("(?:\\\\.|[^"\\\\\n])*"|'(?:\\\\.|[^'\\\\\n])*')|(${WORDS.source})|(\\b\\d[\\d.]*\\b)`, "g"),
	};

	function paint(target, code, language) {
		target.textContent = "";
		let last = 0;
		for (const m of code.matchAll(TOKENS[language] || TOKENS.other)) {
			target.append(code.slice(last, m.index), el("span", m[1] ? "tc" : m[2] ? "ts" : m[3] ? "tk" : "tn", m[0]));
			last = m.index + m[0].length;
		}
		target.append(code.slice(last) + "\n");
	}

	function codeBox(q, box) {
		if (!q.language) q.language = q.languages[0].name;
		if (!q.answer) q.answer = starter(q);
		q.drafts = q.drafts || {};

		box.append(el("p", "hint", `Your code must finish within ${q.time_limit} second${q.time_limit === 1 ? "" : "s"}. Hidden tests run after you submit.`));
		const bar = box.appendChild(el("div", "codebar"));
		const pick = bar.appendChild(document.createElement("select"));
		pick.setAttribute("aria-label", "Language");
		for (const l of q.languages) pick.append(new Option(l.name, l.name, false, l.name === q.language));
		const run = bar.appendChild(el("button", "run", "Run code"));
		run.type = "button";

		const editor = box.appendChild(el("div", "editor"));
		const gutter = editor.appendChild(el("pre", "gutter"));
		gutter.setAttribute("aria-hidden", "true");
		const stack = editor.appendChild(el("div", "stack"));
		const colors = stack.appendChild(el("pre", "colors"));
		colors.setAttribute("aria-hidden", "true");
		const area = stack.appendChild(document.createElement("textarea"));
		Object.assign(area, { value: q.answer, spellcheck: false, autocomplete: "off", maxLength: 20000, wrap: "off" });
		area.setAttribute("aria-label", "Your code. Press Shift and Tab to leave the editor.");
		area.setAttribute("autocapitalize", "off");

		const redraw = () => {
			paint(colors, area.value, q.language);
			gutter.textContent = area.value.split("\n").map((_, i) => i + 1).join("\n");
			area.onscroll();
		};
		area.onscroll = () => {
			colors.scrollTop = gutter.scrollTop = area.scrollTop;
			colors.scrollLeft = area.scrollLeft;
		};
		area.oninput = () => {
			q.answer = area.value;
			redraw();
			changed(q, 1200);
		};
		const insert = (text) => {
			area.setRangeText(text, area.selectionStart, area.selectionEnd, "end");
			area.oninput();
		};
		area.onkeydown = (e) => {
			if (e.key === "Tab" && !e.shiftKey && !e.altKey && !e.ctrlKey) {
				e.preventDefault();
				insert("    ");
			} else if (e.key === "Enter" && !e.isComposing) {
				e.preventDefault();
				const line = area.value.slice(0, area.selectionStart).split("\n").pop();
				insert("\n" + line.match(/^\s*/)[0] + (/[:{]\s*$/.test(line) ? "    " : ""));
			}
		};
		pick.onchange = () => {
			q.drafts[q.language] = q.answer; // coming back to a language brings its code back
			q.language = pick.value;
			area.value = q.answer = q.drafts[q.language] ?? starter(q);
			out.textContent = "";
			redraw();
			changed(q, 0);
		};

		const out = box.appendChild(el("div", "results"));
		out.setAttribute("role", "status");
		if (q.ran) showResults(out, q.ran, q);
		else sampleList(out, q);
		run.onclick = async () => {
			run.disabled = true;
			run.textContent = "Running…";
			try {
				state.pending.delete(q.row);
				const r = await call("run_code", { session, row: q.row, language: q.language, text: q.answer });
				if (r.closed) return ended(r);
				sync(r.seconds_left);
				q.ran = r;
				if (out.isConnected) showResults(out, r, q);
			} catch (e) {
				if (e.status === 403) return lockout(e);
				changed(q, 0);
				out.textContent = e.message;
			} finally {
				run.disabled = false;
				run.textContent = "Run code";
			}
		};
		redraw();
	}

	function exampleCards(out, title, cards) {
		out.append(el("h3", "", title));
		const wrap = out.appendChild(el("div", "examples"));
		for (const [cls, head, parts] of cards) {
			const card = wrap.appendChild(el("div", cls));
			card.append(el("b", "", head));
			for (const [name, value] of parts) card.append(el("span", "", name), el("pre", "", value || "(nothing)"));
		}
	}

	function sampleList(out, q) {
		if (q.samples.length) exampleCards(out, "Examples", q.samples.map((s, i) => ["", `Example ${i + 1}`, [["Input", s.input], ["Should print", s.expected]]]));
	}

	function showResults(out, r, q) {
		out.textContent = "";
		if (r.unavailable) {
			out.append(el("h3", "", "Your code is saved, but it cannot be run right now"), el("p", "muted", "Carry on with the exam. Your code will still be marked."));
			sampleList(out, q);
			return;
		}
		const good = r.results.filter((t) => t.passed).length;
		exampleCards(out, `${good} of ${r.results.length} example${r.results.length === 1 ? "" : "s"} passed`, r.results.map((t, i) => [
			t.passed ? "pass" : "fail",
			`${t.passed ? "✓" : "✕"} Example ${i + 1} ${t.passed ? "passed" : "failed"}`,
			[["Input", t.input], ["Should print", t.expected], t.error ? ["Error", t.error] : ["Your output", t.output]],
		]));
	}

	const status = (q) => (answered(q) ? "answered" : notes.opened.has(q.row) ? "opened" : "new");

	function dress(b, i) {
		const q = state.questions[i], s = status(q), marked = notes.marked.has(q.row);
		b.dataset.state = s;
		b.dataset.marked = +marked;
		b.setAttribute("aria-label", `Question ${i + 1}, ${{ answered: "answered", opened: "opened, not answered", new: "not opened yet" }[s]}${marked ? ", marked to check again" : ""}`);
	}

	function ring(svg, done, total) {
		const share = total ? Math.round((done / total) * 100) : 0;
		svg.querySelector(".arc").style.strokeDasharray = `${share} 100`;
		svg.querySelector(".arc").style.visibility = share ? "visible" : "hidden";
		svg.querySelector("text").textContent = share + "%";
	}

	function numbers() {
		const now = state.questions[state.current], marked = notes.marked.has(now.row);
		$("mark").setAttribute("aria-pressed", marked);
		$("mark").textContent = marked ? "Marked to check again" : "Mark to check again";
		if (rule("one_by_one")) {
			const left = state.total - state.position - 1;
			$("q-after").textContent = left ? `${left} more after this one` : "This is the last question";
			return;
		}
		[...$("numbers").children].forEach((b, i) => {
			dress(b, i);
			b.setAttribute("aria-current", i === state.current);
		});
		const all = state.questions.length, count = (s) => state.questions.filter((q) => status(q) === s).length;
		const done = count("answered");
		$("progress").textContent = `${done} of ${all} answered`;
		$("left").textContent = all - done ? `${all - done} left` : "All done";
		ring($("panel").querySelector(".ring"), done, all);
		$("n-answered").textContent = done;
		$("n-opened").textContent = count("opened");
		$("n-new").textContent = count("new");
		$("n-marked").textContent = state.questions.filter((q) => notes.marked.has(q.row)).length;
	}

	function changed(q, wait) {
		state.pending.set(q.row, q);
		saveState("Saving…");
		numbers();
		clearTimeout(flushTimer);
		flushTimer = setTimeout(flush, wait);
	}

	function saveState(text, bad = 0) {
		$("save-state").textContent = text;
		$("save-state").dataset.bad = bad;
		$("save-state").dataset.saved = +(text === "All answers saved");
	}

	async function flush() {
		if (flushing || !state.running) return;
		clearTimeout(flushTimer);
		flushing = true;
		try {
			while (state.pending.size) {
				const [row, q] = state.pending.entries().next().value;
				state.pending.delete(row);
				try {
					const r = await call("save_answer", { session, row, selected: q.selected, text: q.answer, language: q.language });
					if (r.closed) return ended(r);
					sync(r.seconds_left);
				} catch (e) {
					state.pending.set(row, q);
					throw e;
				}
			}
			saveState("All answers saved");
		} catch (e) {
			if (e.status === 403) return lockout(e);
			saveState("Not saved. Trying again…", 1);
			flushTimer = setTimeout(flush, 4000);
		} finally {
			flushing = false;
		}
	}

	function sync(seconds) {
		deadline = Date.now() + seconds * 1000;
		tick();
	}

	function tick() {
		if (!state.running) return;
		const s = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
		const two = (n) => String(n).padStart(2, "0");
		$("timer").textContent = (s >= 3600 ? Math.floor(s / 3600) + ":" : "") + two(Math.floor((s % 3600) / 60)) + ":" + two(s % 60);
		$("timer").dataset.low = +(s <= 300);
		if (!s) submit();
	}

	async function submit() {
		if (state.submitting) return;
		state.submitting = true;
		$("cover-main").disabled = true;
		try {
			while (flushing) await new Promise((r) => setTimeout(r, 100));
			await flush();
			if (!state.running) return;
			if (state.pending.size && deadline > Date.now()) throw new Error("Some answers are not saved yet. Check your internet connection and try again.");
			ended(await call("submit", { session }));
		} catch (e) {
			if (!state.running) return;
			cover("submit", "Not submitted yet", "Your exam is still open.", "Try again", submit);
			$("cover-error").textContent = e.message;
			if (deadline <= Date.now()) setTimeout(submit, 5000);
		} finally {
			state.submitting = false;
			$("cover-main").disabled = false;
		}
	}

	function ended(r) {
		state.running = false;
		remember(null);
		try { sessionStorage.removeItem(store + "-notes"); } catch (e) { /* private mode */ }
		state.stream?.getTracks().forEach((t) => { t.onended = t.onmute = null; t.stop(); });
		closeScreen();
		audio?.close().catch(() => {});
		navigator.keyboard?.unlock?.();
		if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
		const why = {
			"Time over": "Time ran out, so your saved answers were submitted.",
			"Violation limit": "The exam was submitted because the exam screen was left too many times.",
			Cancelled: "The recruiter cancelled this exam.",
		}[r.reason] || "Your answers were submitted.";
		const next = r.result ? ` Your score is ${r.percentage}%. Result: ${r.result}.` : " The recruitment team will contact you about the result.";
		message(r.reason === "Cancelled" ? "Exam cancelled" : "Exam submitted", why + (r.reason === "Cancelled" ? "" : next) + " You can close this page.");
	}

	function lockout(e) {
		if (lockedOut) return;
		lockedOut = true;
		state.running = false;
		state.stream?.getTracks().forEach((t) => { t.onended = t.onmute = null; t.stop(); });
		closeScreen();
		if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
		message("The exam cannot continue here", e.message);
	}

	/* ---------- proctoring ---------- */

	function violations(n) {
		if (!n) return;
		$("warnings").textContent = info.auto_submit ? `Violations: ${n} of ${info.max_violations} allowed` : `Violations: ${n}`;
		$("warnings").dataset.bad = 1;
	}

	async function report(event, tries = 0) {
		if (!state.running) return;
		try {
			const r = await call("log_event", { session, event }, true);
			if (r.closed) return ended(r);
			violations(r.violations);
		} catch (e) {
			if (e.status === 403) return lockout(e);
			if (tries < 10) setTimeout(() => report(event, tries + 1), 3000);
		}
	}

	async function snap() {
		// No picture while the camera is off or still warming up: it would only be black.
		if (!live("video") || Date.now() - state.opened < 1500) return;
		const picture = state.running && photo();
		if (!picture) return;
		try {
			const r = await call("snapshot", { session, photo: picture });
			if (r.closed) ended(r);
		} catch (e) { /* the next snapshot will try again */ }
	}

	function cover(kind, title, body, action, fn, back) {
		state.covered = kind;
		$("cover-title").textContent = title;
		$("cover-body").textContent = body;
		$("cover-error").textContent = "";
		$("cover-main").textContent = action;
		$("cover-main").onclick = fn;
		$("cover-back").hidden = !back;
		$("cover").dataset.kind = back ? "summary" : kind; // only the summary lets the page show through
		for (const id of ["open-list", "cover-warn"]) $(id).hidden = true;
		$("exam").inert = true;
		$("cover").hidden = false;
		$("cover-main").focus();
	}

	function uncover() {
		state.covered = "";
		$("cover").hidden = true;
		$("exam").inert = false;
	}

	function left(event) {
		if (!state.running || state.asking) return;
		report(event);
		flush();
		setTimeout(snapScreen, 1200); // by then the screen shows where they went
		if (state.covered !== "device")
			cover("left", "You left the exam screen", "This has been recorded. The questions stay hidden and the clock keeps running until you return.", "Return to the exam", comeBack);
	}

	function deviceLost(kind) {
		const [event, title, body, action] = {
			video: ["camera_lost", "Your camera stopped", "The exam continues only with the camera and microphone on. The clock keeps running.", "Turn it on again"],
			audio: ["mic_lost", "Your microphone stopped", "The exam continues only with the camera and microphone on. The clock keeps running.", "Turn it on again"],
			screen: ["screen_lost", "Your screen is not shared any more", "The exam continues only while your whole screen is shared. The clock keeps running.", "Share it again"],
			second: ["second_screen", "A second screen is connected", "Disconnect it to continue. The clock keeps running.", "I have disconnected it"],
		}[kind];
		report(event);
		cover("device", title, body, action, comeBack);
	}

	async function comeBack() {
		state.asking = true; // the browser's permission box takes focus; that is not leaving
		try {
			if (!devicesReady()) await openDevices();
			if (!devicesReady()) throw new Error("Turn on both the camera and the microphone.");
			if (!ready()) await openScreen();
			oneScreen();
			try {
				await fullscreen();
			} catch (e) {
				// Choosing a screen can use up the click that full screen needs.
				$("cover-main").textContent = "Return to the exam";
				throw new Error("Press the button once more to go back to full screen.");
			}
			uncover();
			setTimeout(() => { snap(); snapScreen(); }, 1600);
		} catch (e) {
			$("cover-error").textContent = e.message;
		} finally {
			setTimeout(() => (state.asking = false), 300);
		}
	}

	document.addEventListener("visibilitychange", () => document.hidden && left("tab_hidden"));
	window.addEventListener("blur", () => left("window_blur"));
	document.addEventListener("fullscreenchange", () => !document.fullscreenElement && left("fullscreen_exit"));
	window.addEventListener("beforeunload", (e) => state.running && e.preventDefault());

	const block = (event) => (e) => {
		e.preventDefault();
		if (state.running) report(event);
	};
	document.addEventListener("contextmenu", block("right_click"));
	for (const type of ["copy", "cut", "paste", "drop"]) document.addEventListener(type, block("clipboard"));
	document.addEventListener("dragstart", (e) => e.preventDefault());
	document.addEventListener("keydown", (e) => {
		if (!state.running) return;
		const key = e.key.toLowerCase();
		const mod = e.ctrlKey || e.metaKey;
		const blocked =
			/^f\d+$/.test(key) || key === "printscreen" || key === "contextmenu" || key === "escape" || e.altKey && ["tab", "arrowleft", "arrowright", "f4"].includes(key) ||
			mod && !["a", "z", "y", "backspace", "delete", "arrowleft", "arrowright", "arrowup", "arrowdown", "home", "end", "control", "meta", "shift", "alt"].includes(key) && !(e.ctrlKey && e.altKey);
		if (!blocked) return;
		e.preventDefault();
		e.stopPropagation();
		if (!e.repeat) report(mod && ["c", "x", "v"].includes(key) ? "clipboard" : "shortcut");
	}, true);

	/* ---------- buttons ---------- */

	$("allow").onclick = async () => {
		$("device-error").textContent = "";
		try { await openDevices(); } catch (e) { $("device-error").textContent = e.message; }
	};
	$("share").onclick = async () => {
		$("device-error").textContent = "";
		try { await openScreen(); } catch (e) { $("device-error").textContent = e.message; }
	};
	$("consent").onchange = showDevices;
	$("start").onclick = start;
	$("prev").onclick = () => show(state.current - 1);
	$("next").onclick = () => (rule("one_by_one") ? nextQuestion() : show(state.current + 1));
	$("clear").onclick = () => {
		const q = state.questions[state.current];
		q.selected = [];
		q.answer = q.type === "Coding" ? starter(q) : "";
		q.ran = null;
		changed(q, 0);
		show(state.current);
	};
	$("mark").onclick = () => {
		const row = state.questions[state.current].row;
		if (!notes.marked.delete(row)) notes.marked.add(row);
		keepNotes();
		numbers();
	};
	$("finish").onclick = () => {
		const one = rule("one_by_one");
		const open = state.questions.map((q, i) => i).filter((i) => !answered(state.questions[i]));
		const later = one ? state.total - state.position - 1 : 0;
		const s = Math.max(0, (deadline - Date.now()) / 1000), min = Math.floor(s / 60);
		const time = min ? `${min} minute${min === 1 ? "" : "s"} left` : "less than a minute left";
		const all = state.questions.length;
		const body = one
			? [later && `${later} question${later === 1 ? " has" : "s have"} not been opened yet.`, open.length && "This question has no answer.", `You have ${time}.`].filter(Boolean).join(" ")
			: `You answered ${open.length ? `${all - open.length} of ${all}` : `all ${all}`} questions and have ${time}.`;
		cover("submit", "Submit your exam?", body, "Submit exam", submit, true);
		$("cover-warn").hidden = false;
		$("cover").querySelector(".ring").toggleAttribute("hidden", one);
		if (one) return;
		ring($("cover").querySelector(".ring"), all - open.length, all);
		const marked = state.questions.filter((q) => notes.marked.has(q.row)).length;
		const unseen = open.filter((i) => status(state.questions[i]) === "new").length;
		const list = $("open-numbers");
		list.textContent = "";
		// Marked questions are listed too, even when answered: this is the last chance to look at them.
		const rows = state.questions.map((q, i) => i).filter((i) => open.includes(i) || notes.marked.has(state.questions[i].row));
		if (!rows.length) return;
		for (const i of rows) {
			const b = list.appendChild(el("button", "", i + 1));
			b.type = "button";
			dress(b, i);
			b.onclick = () => { uncover(); show(i); };
		}
		$("open-title").textContent = [open.length && `${open.length} not answered`, marked && `${marked} marked to check again`].filter(Boolean).join(", ");
		$("open-note").textContent = unseen ? `${unseen} not opened yet` : "";
		$("open-list").hidden = false;
	};
	$("cover-back").onclick = uncover;
	window.addEventListener("hashchange", () => !state.running && location.reload());

	boot();
})();
