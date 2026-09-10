import VerifyEmailClient from "@/components/verify-email-client";

type VerifyEmailPageProps = {
  searchParams?: {
    token?: string | string[];
  };
};

export default function VerifyEmailPage({ searchParams }: VerifyEmailPageProps) {
  const rawToken = searchParams?.token;
  const token = Array.isArray(rawToken) ? rawToken[0] : rawToken;

  return <VerifyEmailClient token={token?.trim() ?? ""} />;
}
