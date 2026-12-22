import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { COOKIE, password, same, token } from "@/lib/auth";

async function signIn(form: FormData) {
  "use server";
  if (password() && !same(String(form.get("password") ?? ""), password())) {
    await new Promise((r) => setTimeout(r, 1200)); // slow down guessing
    redirect("/login?wrong=1");
  }
  (await cookies()).set(COOKIE, token(), { httpOnly: true, sameSite: "lax", secure: process.env.ATLAS_HTTPS === "true", maxAge: 60 * 60 * 24 * 30, path: "/" });
  redirect("/");
}

export default async function Login({ searchParams }: { searchParams: Promise<{ wrong?: string }> }) {
  const { wrong } = await searchParams;
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <form action={signIn} className="w-full max-w-xs space-y-4">
        <h1 className="text-2xl font-semibold">ATLAS AI</h1>
        <label className="block text-sm text-soft">Password
          <input name="password" type="password" autoFocus required className="field mt-1.5 w-full" />
        </label>
        {wrong && <p role="alert" className="text-sm text-down">That password is not right.</p>}
        <button className="btn-primary w-full justify-center">Sign in</button>
      </form>
    </main>
  );
}
