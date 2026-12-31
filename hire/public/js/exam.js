/* Candidate exam page. The server enforces time, marks and the violation limit. */
(() => {
	"use strict";
	const $ = (id) => document.getElementById(id);
	const API = "/api/method/hire.api.";
	const token = location.hash.slice(1);
	const store = "ha-session-" + token.slice(0, 12);
	const state = { stream: null, running: false, asking: false, current: 0, questions: [], pending: new Map(), covered: "" };
	let info, audio, deadline, flushTimer, flushing = false, lockedOut = false;

	const remember = (value) => {
		try {
			if (value === undefined) return sessionStorage.getItem(store);
			value === null ? sessionStorage.removeItem(store) : sessionStorage.setItem(store, value);
		} catch (e) { /* private mode: the exam still works, only reload-resume is lost */ }
		return null;
	};
	let session = remember();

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
			"The exam runs in full screen. Do not switch to another tab, window or app.",
			info.auto_submit
				? `Leaving the exam screen or turning off the camera or microphone counts as a violation. ${limit ? `You may have ${limit}; the next one submits your exam.` : "The first one submits your exam."}`
				: "Leaving the exam screen or turning off the camera or microphone is recorded for the recruiter.",
			"Right-click, copy, paste and developer shortcuts are turned off.",
			"Answers save as you go. The exam is submitted when time runs out.",
			"Close other apps and mute notifications before you start.",
		];
		for (const r of rules) $("rules").appendChild(document.createElement("li")).textContent = r;
		if (info.status === "In Progress") $("start").textContent = "Continue exam";
		$("intro").hidden = false;

		if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
			$("allow").disabled = true;
			$("device-error").textContent = "This browser cannot use the camera here. Open the link in Chrome or Edge, with an address that starts with https.";
		} else if (!document.documentElement.requestFullscreen) {
			$("allow").disabled = true;
			$("device-error").textContent = "This device does not support full screen. Please use a laptop or desktop computer.";
		}
	}

	const live = (kind) => {
		const track = state.stream?.getTracks().find((t) => t.kind === kind);
		return !!track && track.readyState === "live" && track.enabled && !track.muted;
	};
	const devicesReady = () => live("video") && live("audio");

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
		$("start").disabled = !(cam && mic && $("consent").checked);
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
			await fullscreen();
			const data = await call("start", { session, photo: photo() || "", consent: 1 });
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
		Object.assign(state, { questions: data.questions, running: true });
		$("intro").hidden = true;
		$("exam").hidden = false;
		$("bar-title").textContent = info.exam;
		data.questions.forEach((q, i) => {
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
		if (data.snapshot_interval) setInterval(snap, data.snapshot_interval * 1000);
		if (window.screen.isExtended) report("extended_display");
		// Anything lost between pressing Start and now.
		if (!document.fullscreenElement) left("fullscreen_exit");
		else if (!devicesReady()) deviceLost(live("video") ? "audio" : "video");
	}

	const answered = (q) => (q.type === "Descriptive" ? !!q.answer.trim() : q.selected.length > 0);
	const words = (s) => (s.trim() ? s.trim().split(/\s+/).length : 0);

	function show(i) {
		flush();
		state.current = i;
		const q = state.questions[i];
		$("q-title").textContent = `Question ${i + 1} of ${state.questions.length}`;
		$("q-marks").textContent = `${q.marks} mark${q.marks === 1 ? "" : "s"}` + (q.negative_marks ? `, minus ${q.negative_marks} if wrong` : "");
		$("q-text").innerHTML = q.text; // written by HR and cleaned by Frappe
		const box = $("q-answer");
		box.textContent = "";
		if (q.type === "Descriptive") {
			const area = document.createElement("textarea");
			const count = document.createElement("p");
			count.className = "muted";
			area.setAttribute("aria-label", "Your answer");
			area.spellcheck = false;
			area.autocomplete = "off";
			area.maxLength = 20000;
			area.value = q.answer;
			const tally = () => (count.textContent = `${words(area.value)}${q.word_limit ? ` of ${q.word_limit}` : ""} words`);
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
			hint.className = "muted";
			hint.textContent = many ? "Choose every correct option" : "Choose one option";
			for (const o of q.options) {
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
				label.append(input, Object.assign(document.createElement("span"), { textContent: o.text }));
				box.append(label);
			}
		}
		$("prev").disabled = i === 0;
		$("next").disabled = i === state.questions.length - 1;
		$("question").focus({ preventScroll: true });
		window.scrollTo(0, 0);
		numbers();
	}

	function numbers() {
		[...$("numbers").children].forEach((b, i) => {
			const done = answered(state.questions[i]);
			b.dataset.done = +done;
			b.setAttribute("aria-current", i === state.current);
			b.setAttribute("aria-label", `Question ${i + 1}, ${done ? "answered" : "not answered"}`);
		});
		$("progress").textContent = `${state.questions.filter(answered).length} of ${state.questions.length} answered`;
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
					const r = await call("save_answer", { session, row, selected: q.selected, text: q.answer });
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
		state.stream?.getTracks().forEach((t) => { t.onended = t.onmute = null; t.stop(); });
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
		if (state.covered !== "device")
			cover("left", "You left the exam screen", "This has been recorded. The questions stay hidden and the clock keeps running until you return.", "Return to the exam", comeBack);
	}

	function deviceLost(kind) {
		report(kind === "video" ? "camera_lost" : "mic_lost");
		cover("device", kind === "video" ? "Your camera stopped" : "Your microphone stopped", "The exam continues only with both on. The clock keeps running.", "Turn it on again", comeBack);
	}

	async function comeBack() {
		state.asking = true; // the browser's permission box takes focus; that is not leaving
		try {
			if (!devicesReady()) await openDevices();
			if (!devicesReady()) throw new Error("Turn on both the camera and the microphone.");
			await fullscreen();
			uncover();
			setTimeout(snap, 1600);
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
	$("consent").onchange = showDevices;
	$("start").onclick = start;
	$("prev").onclick = () => show(state.current - 1);
	$("next").onclick = () => show(state.current + 1);
	$("clear").onclick = () => {
		const q = state.questions[state.current];
		q.selected = [];
		q.answer = "";
		changed(q, 0);
		show(state.current);
	};
	$("finish").onclick = () => {
		const open = state.questions.filter((q) => !answered(q)).length;
		cover("submit", "Submit your exam?", open ? `${open} question${open === 1 ? " is" : "s are"} not answered. You cannot come back after submitting.` : "All questions are answered. You cannot come back after submitting.", "Submit exam", submit, true);
	};
	$("cover-back").onclick = uncover;
	window.addEventListener("hashchange", () => !state.running && location.reload());

	boot();
})();
