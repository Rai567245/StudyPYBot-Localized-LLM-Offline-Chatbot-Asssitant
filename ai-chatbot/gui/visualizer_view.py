"""Step-by-step code visualizer for the Code tab (mixed into StudyPYGUI)."""
import tkinter as tk

from ai.error_explainer import explain
from app.tracer import build_tracer, read_trace

class VisualizerMixin:
    def _code_visualize(self):
        if self._code_st is not None:
            return
        code = self.code_editor.get("1.0", "end-1c")
        if not code.strip():
            self.show_toast("Write some code first")
            return
        self._viz_exit(message="Tracing…")
        self._code_error = None
        self.code_explain_btn.pack_forget()
        self.code_status.config(text="Tracing…", fg=self.t["warn"])
        self.code_run_btn.pack_forget()
        self.code_stop_btn.pack(side="left", padx=(4, 0))
        self._code_st = self._exec_async(build_tracer(code), self._viz_done)

    def _viz_done(self, res):
        t = self.t
        self._code_st = None
        try:
            self.code_stop_btn.pack_forget()
            self.code_run_btn.pack(side="left", padx=(4, 0))
        except tk.TclError:
            return
        if res.get("stopped"):
            self._fill_output(self.code_out, dim_msg="Stopped.")
            self.code_status.config(text="Stopped", fg=t["muted"])
            return
        report = read_trace(res.get("out", ""))
        if report is None:
            self._fill_output(self.code_out, "", res.get("err", ""),
                              dim_msg="This program ran too long to trace." if res.get("timeout") else None)
            self.code_status.config(text="Could not trace this code", fg=t["danger"])
            return
        if report["error"]:
            self._log_mistake("Visualize", report["error"])
        if report["error"] and len(report["steps"]) <= 1:     # it never started: syntax error
            self._fill_output(self.code_out, "", report["error"])
            self._code_error = (report["error"], False)
            self.code_explain_btn.pack(side="right")
            self.code_status.config(text="Syntax error", fg=t["danger"])
            return
        if not report["steps"]:
            self._fill_output(self.code_out, dim_msg="Nothing to trace.")
            self.code_status.config(text="")
            return
        self._viz = {"steps": report["steps"], "i": 0, "out": report["out"],
                     "error": report["error"], "note": report["note"]}
        self.viz_ctl.pack(side="left")
        self.code_out.config(height=11)
        self.code_status.config(text="Visualizer", fg=t["muted"])
        if report["error"]:
            self._code_error = (report["error"], False)
        self._viz_render()

    def _viz_step(self, delta):
        v = self._viz
        if v is None:
            return
        v["i"] = max(0, min(len(v["steps"]) - 1, v["i"] + delta))
        self._viz_render()

    def _viz_toggle_play(self):
        if self._viz is None:
            return
        if self._viz_job is not None:
            self._viz_stop_play()
        else:
            if self._viz["i"] >= len(self._viz["steps"]) - 1:
                self._viz["i"] = 0
            self.viz_play_lbl.config(text="Pause")
            self._viz_tick()

    def _viz_stop_play(self):
        if self._viz_job is not None:
            self.root.after_cancel(self._viz_job)
            self._viz_job = None
        try:
            self.viz_play_lbl.config(text="Play")
        except tk.TclError:
            pass

    def _viz_tick(self):
        v = self._viz
        if v is None or v["i"] >= len(v["steps"]) - 1:
            self._viz_stop_play()
            return
        v["i"] += 1
        self._viz_render()
        self._viz_job = self.root.after(700, self._viz_tick)

    def _viz_render(self):
        v, ed, out = self._viz, self.code_editor, self.code_out
        if v is None:
            return
        i, n = v["i"], len(v["steps"])
        st = v["steps"][i]
        ed.tag_remove("curline", "1.0", "end")
        ed.tag_remove("errline", "1.0", "end")
        end, failed = st.get("end"), bool(v["error"])
        if st["line"]:
            ed.tag_add("errline" if end and failed else "curline", f"{st['line']}.0", f"{st['line'] + 1}.0")
            ed.see(f"{st['line']}.0")
        self.viz_pos.config(text=f"Step {i + 1} of {n}")
        out.config(state="normal")
        out.delete("1.0", "end")
        if end:
            head = "Stopped by an error" if failed else "Finished. Final values:"
        else:
            head = f"About to run line {st['line']}" + (f"  (inside {st['fn']}())" if st["fn"] else "")
        out.insert("end", head + "\n", "viz_h")
        if st["vars"]:
            for name, value in st["vars"]:
                out.insert("end", f"  {name}", "viz_var")
                out.insert("end", f" = {value}\n")
        else:
            out.insert("end", "  (no variables yet)\n", "dim")
        printed = v["out"][:st["o"]]
        if printed.strip():
            out.insert("end", "\nPrinted so far\n", "viz_h")
            out.insert("end", printed.rstrip("\n") + "\n")
        if end and failed:
            out.insert("end", "\n" + explain(v["error"])[0] + "\n", "err")
        if end and v["note"]:
            out.insert("end", "\n" + v["note"] + "\n", "dim")
        out.config(state="disabled")
        out.see("1.0")

    def _viz_exit(self, message="Press Run to see the output here."):
        self._viz_stop_play()
        if self._viz is None and message != "Tracing…":
            return
        self._viz = None
        try:
            self.viz_ctl.pack_forget()
            self.code_editor.tag_remove("curline", "1.0", "end")
            self.code_out.config(height=7)
            self._fill_output(self.code_out, dim_msg=message)
        except tk.TclError:
            pass