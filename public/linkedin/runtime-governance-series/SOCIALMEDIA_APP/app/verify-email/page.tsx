import VerifyEmailClient from "@/components/verify-email-client";

type VerifyEmailPageProps = {
  searchParams: Promise<{
    token?: string | string[];
  }>;
};

export default async function VerifyEmailPage({
  searchParams,
}: VerifyEmailPageProps) {
  const params = await searchParams;
  const rawToken = params.token;

  const token =
    typeof rawToken === "string"
      ? rawToken.trim()
      : Array.isArray(rawToken)
        ? rawToken[0]?.trim()
        : undefined;

  return <VerifyEmailClient token={token ?? ""} />;
}
