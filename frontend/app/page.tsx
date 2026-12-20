import { UploadForm } from "@/components/UploadForm";
import { AppHeader } from "@/components/AppHeader";
import { PipelineArt } from "@/components/PipelineArt";

const POINTS = [
  ["Symbol", "Pins are read from your pinout images and checked against the datasheet. You confirm every pin before export."],
  ["Footprint", "Package, pitch and dimensions come from the datasheet's outline table, turned into an IPC-7351B land pattern."],
  ["Export", "KiCad, EAGLE / Fusion and EasyEDA files, plus a package with the footprint and a 3D model."],
];

export default function HomePage() {
  return (
    <>
      <AppHeader />
      <main className="relative mx-auto grid max-w-[1480px] items-center gap-10 px-8 py-6 lg:min-h-[calc(100vh-57px)] lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:gap-14">
        <section className="animate-fade-up">
          <div className="-mx-5 -mt-4 mb-0 rounded-2xl bg-ink-900/80 px-5 pb-5 pt-4 backdrop-blur-[3px]">
          <h1 className="max-w-[15ch] text-4xl font-semibold leading-[1.06] tracking-tight text-neutral-50 sm:text-5xl xl:text-6xl">
            Datasheet in. Symbol and footprint out.
          </h1>
          <p className="mt-4 max-w-[52ch] text-[16px] leading-relaxed text-neutral-400">
            Give it a part number, the datasheet and a couple of pinout screenshots. It drafts the library parts, shows you where each value came from, and exports files your EDA tool opens.
          </p>
          </div>

          <div className="mt-8 rounded-xl border border-ink-700 bg-ink-800 p-4 shadow-[var(--panel-shadow)]">
            <PipelineArt />
          </div>

          <dl className="mt-7 grid gap-4 sm:grid-cols-3 -mx-3 rounded-xl bg-ink-900/75 p-3 backdrop-blur-[2px]">
            {POINTS.map(([title, body]) => (
              <div key={title}>
                <dt className="text-[14px] font-semibold text-neutral-100">{title}</dt>
                <dd className="mt-1 text-[13px] leading-relaxed text-neutral-400">{body}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="animate-fade-up panel p-6" style={{ animationDelay: "80ms" }}>
          <h2 className="mb-4 text-lg font-semibold text-neutral-50">Start a part</h2>
          <UploadForm />
        </section>
      </main>
    </>
  );
}
