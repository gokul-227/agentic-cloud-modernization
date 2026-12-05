import { Boxes, Cloud, GitPullRequest, Radar, ShieldCheck, Workflow } from "lucide-react";
import Link from "next/link";

const BRAND = process.env.NEXT_PUBLIC_BRAND_NAME ?? "Agentic Cloud Factory";

const ENGINES = [
  {
    icon: Radar,
    title: "Intelligence engine",
    text: "Indexes repositories, cloud accounts and data pipelines into one knowledge graph, then scores health, technical debt and cloud readiness.",
  },
  {
    icon: GitPullRequest,
    title: "Agentic engineering engine",
    text: "Specialist agents plan, change, test and review code in isolated sandboxes, then open a draft pull request with evidence for a human to approve.",
  },
  {
    icon: Cloud,
    title: "Cloud transformation engine",
    text: "Designs comparable target architectures on AWS, Azure and GCP, plans migration waves and generates validated infrastructure as code.",
  },
];

const PRINCIPLES = [
  { icon: ShieldCheck, text: "Every change arrives as a reviewed pull request. Agents never merge, deploy or apply on their own." },
  { icon: Workflow, text: "Untrusted code runs only in isolated execution environments, never in the control plane." },
  { icon: Boxes, text: "Tenant isolation enforced in the database, with a tamper-evident audit trail of every human and agent action." },
];

export default function Landing() {
  return (
    <div className="min-h-screen bg-white dark:bg-slate-950">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <span className="flex items-center gap-2 font-semibold">
          <Boxes className="size-5 text-brand-600" aria-hidden /> {BRAND}
        </span>
        <Link href="/login/" className="rounded-md bg-brand-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-700">
          Sign in
        </Link>
      </header>
      <main className="mx-auto max-w-6xl px-6">
        <section className="py-20">
          <p className="text-sm font-medium text-brand-600">Agentic engineering and cloud modernization</p>
          <h1 className="mt-3 max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">
            Understand, modernize and operate your software and cloud estate from one platform.
          </h1>
          <p className="mt-5 max-w-2xl text-lg text-slate-600 dark:text-slate-400">
            Connect repositories and cloud accounts. Get an assessment, three comparable target architectures and a migration
            plan, then let governed AI agents deliver the changes as pull requests your team approves.
          </p>
          <div className="mt-8 flex gap-3">
            <Link href="/login/" className="rounded-md bg-brand-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-700">
              Get started
            </Link>
          </div>
        </section>
        <section className="grid gap-6 pb-16 md:grid-cols-3">
          {ENGINES.map(({ icon: Icon, title, text }) => (
            <div key={title} className="rounded-lg border border-slate-200 p-6 dark:border-slate-800">
              <Icon className="size-6 text-brand-600" aria-hidden />
              <h2 className="mt-4 font-semibold">{title}</h2>
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{text}</p>
            </div>
          ))}
        </section>
        <section className="border-t border-slate-200 py-14 dark:border-slate-800">
          <h2 className="text-lg font-semibold">Built for governed automation</h2>
          <ul className="mt-6 grid gap-6 md:grid-cols-3">
            {PRINCIPLES.map(({ icon: Icon, text }) => (
              <li key={text} className="flex gap-3 text-sm text-slate-600 dark:text-slate-400">
                <Icon className="mt-0.5 size-5 shrink-0 text-brand-600" aria-hidden /> {text}
              </li>
            ))}
          </ul>
        </section>
      </main>
      <footer className="border-t border-slate-200 py-6 text-center text-xs text-slate-500 dark:border-slate-800">
        © {new Date().getFullYear()} {BRAND}
      </footer>
    </div>
  );
}
