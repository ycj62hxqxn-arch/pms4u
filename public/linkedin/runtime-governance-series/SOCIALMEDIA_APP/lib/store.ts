import type { UserRecord } from "./auth";
import type { PostRecord } from "./feed";
import { getPool } from "./db/client";

type UserRow = {
  id: string;
  name: string;
  email: string;
  password_hash: string;
  created_at: Date | string;
  email_verified: boolean | null;
  verification_token: string | null;
  verification_token_hash: string | null;
  verification_token_expires_at: Date | string | null;
  password_reset_token_hash: string | null;
  password_reset_token_expires_at: Date | string | null;
  terms_accepted_at: Date | string | null;
  bio: string | null;
  location: string | null;
  role: string | null;
  pms_member_id: string | null;
  pms_workspace: string | null;
  connected_to: string[] | null;
  avatar: string | null;
  website: string | null;
  followers: string[] | null;
  following: string[] | null;
};

function iso(value: Date | string): string {
  return value instanceof Date ? value.toISOString() : new Date(value).toISOString();
}

function optionalIso(value: Date | string | null): string | undefined {
  return value ? iso(value) : undefined;
}

function rowToUser(row: UserRow): UserRecord {
  return {
    id: row.id,
    name: row.name,
    email: row.email,
    passwordHash: row.password_hash,
    createdAt: iso(row.created_at),
    emailVerified: row.email_verified ?? undefined,
    verificationToken: row.verification_token ?? undefined,
    verificationTokenHash: row.verification_token_hash ?? undefined,
    verificationTokenExpiresAt: optionalIso(row.verification_token_expires_at),
    passwordResetTokenHash: row.password_reset_token_hash ?? undefined,
    passwordResetTokenExpiresAt: optionalIso(row.password_reset_token_expires_at),
    termsAcceptedAt: optionalIso(row.terms_accepted_at),
    bio: row.bio ?? undefined,
    location: row.location ?? undefined,
    role: row.role ?? undefined,
    pmsMemberId: row.pms_member_id ?? undefined,
    pmsWorkspace: row.pms_workspace ?? undefined,
    connectedTo: row.connected_to ?? [],
    avatar: row.avatar ?? undefined,
    website: row.website ?? undefined,
    followers: row.followers ?? [],
    following: row.following ?? [],
  };
}

function rowToPost(row: Record<string, unknown>): PostRecord {
  const value = (key: string) => row[key] ?? undefined;

  return {
    id: String(row.id),
    authorId: value("author_id") as string | undefined,
    authorName: String(row.author_name),
    authorEmail: String(row.author_email),
    text: String(row.text),
    createdAt: iso(row.created_at as Date | string),
    likes: (row.likes as string[] | null) ?? [],
    comments: (row.comments as PostRecord["comments"] | null) ?? [],
    mediaUrl: value("media_url") as string | undefined,
    mediaType: value("media_type") as PostRecord["mediaType"],
    constitutionalReceiptId: value("constitutional_receipt_id") as string | undefined,
    constitutionalDecision: value("constitutional_decision") as PostRecord["constitutionalDecision"],
    constitutionalHash: value("constitutional_hash") as string | undefined,
    constitutionalRuntimeVersion: value("constitutional_runtime_version") as string | undefined,
    kgeReasoningTraceId: value("kge_reasoning_trace_id") as string | undefined,
    kgeTraceHash: value("kge_trace_hash") as string | undefined,
    kgeClaimId: value("kge_claim_id") as string | undefined,
    kgeReasoningDecision: value("kge_reasoning_decision") as PostRecord["kgeReasoningDecision"],
    kgeReasoningScore: value("kge_reasoning_score") as number | undefined,
    kgeReasoningExplanation: value("kge_reasoning_explanation") as string | undefined,
    kgeReasoningSummary: value("kge_reasoning_summary") as string | undefined,
    kgeConcepts: (row.kge_concepts as string[] | null) ?? [],
    kgeNodeCount: value("kge_node_count") as number | undefined,
    kgeRelationCount: value("kge_relation_count") as number | undefined,
    kgeEvidenceCount: value("kge_evidence_count") as number | undefined,
  };
}

export const store = {
  async readUsers(): Promise<UserRecord[]> {
    const result = await getPool().query<UserRow>(
      "SELECT * FROM users ORDER BY created_at ASC",
    );
    return result.rows.map(rowToUser);
  },

  async writeUsers(users: UserRecord[]): Promise<void> {
    const client = await getPool().connect();

    try {
      await client.query("BEGIN");

      for (const user of users) {
        await client.query(
          `INSERT INTO users (
            id, name, email, password_hash, created_at,
            email_verified, verification_token, verification_token_hash, verification_token_expires_at, terms_accepted_at,
            bio, location, role, pms_member_id, pms_workspace,
            connected_to, avatar, website, followers, following
          ) VALUES (
            $1,$2,$3,$4,$5,$6,$7,$8,$9,$10,
            $11,$12,$13,$14,$15,$16::jsonb,$17,$18,$19::jsonb,$20::jsonb
          )
          ON CONFLICT (id) DO UPDATE SET
            name = EXCLUDED.name,
            email = EXCLUDED.email,
            password_hash = EXCLUDED.password_hash,
            created_at = EXCLUDED.created_at,
            email_verified = EXCLUDED.email_verified,
            verification_token = EXCLUDED.verification_token,
            verification_token_hash = EXCLUDED.verification_token_hash,
            verification_token_expires_at = EXCLUDED.verification_token_expires_at,
            terms_accepted_at = EXCLUDED.terms_accepted_at,
            bio = EXCLUDED.bio,
            location = EXCLUDED.location,
            role = EXCLUDED.role,
            pms_member_id = EXCLUDED.pms_member_id,
            pms_workspace = EXCLUDED.pms_workspace,
            connected_to = EXCLUDED.connected_to,
            avatar = EXCLUDED.avatar,
            website = EXCLUDED.website,
            followers = EXCLUDED.followers,
            following = EXCLUDED.following`,
          [
            user.id,
            user.name,
            user.email,
            user.passwordHash,
            user.createdAt,
            user.emailVerified ?? null,
            user.verificationToken ?? null,
            user.verificationTokenHash ?? null,
            user.verificationTokenExpiresAt ?? null,
            user.termsAcceptedAt ?? null,
            user.bio ?? null,
            user.location ?? null,
            user.role ?? null,
            user.pmsMemberId ?? null,
            user.pmsWorkspace ?? null,
            JSON.stringify(user.connectedTo ?? []),
            user.avatar ?? null,
            user.website ?? null,
            JSON.stringify(user.followers ?? []),
            JSON.stringify(user.following ?? []),
          ],
        );
      }

      await client.query("COMMIT");
    } catch (error) {
      await client.query("ROLLBACK");
      throw error;
    } finally {
      client.release();
    }
  },


async rotateEmailVerificationToken(
  email: string,
  tokenHash: string,
  expiresAt: Date,
): Promise<UserRecord | null> {
  const result = await getPool().query<UserRow>(
    `UPDATE users
     SET verification_token = NULL,
         verification_token_hash = $2,
         verification_token_expires_at = $3
     WHERE LOWER(email) = LOWER($1)
       AND COALESCE(email_verified, FALSE) = FALSE
     RETURNING *`,
    [email, tokenHash, expiresAt.toISOString()],
  );

  if (!result.rowCount) return null;

  return rowToUser(result.rows[0]);
},

  async rotateEmailVerificationTokenWithPrevious(
    email: string,
    tokenHash: string,
    expiresAt: Date,
  ): Promise<{
    user: UserRecord;
    previousTokenHash?: string;
    previousTokenExpiresAt?: string;
  } | null> {
    const result = await getPool().query<
      UserRow & {
        previous_verification_token_hash: string | null;
        previous_verification_token_expires_at: string | Date | null;
      }
    >(
      `WITH previous AS (
         SELECT
           id,
           verification_token_hash AS previous_verification_token_hash,
           verification_token_expires_at AS previous_verification_token_expires_at
         FROM users
         WHERE LOWER(email) = LOWER($1)
           AND COALESCE(email_verified, FALSE) = FALSE
         FOR UPDATE
       ),
       updated AS (
         UPDATE users AS u
         SET verification_token = NULL,
             verification_token_hash = $2,
             verification_token_expires_at = $3
         FROM previous
         WHERE u.id = previous.id
         RETURNING u.*
       )
       SELECT
         updated.*,
         previous.previous_verification_token_hash,
         previous.previous_verification_token_expires_at
       FROM updated
       JOIN previous ON updated.id = previous.id`,
      [email, tokenHash, expiresAt.toISOString()],
    );

    if (!result.rowCount) return null;

    const row = result.rows[0];
    const previousExpiry = row.previous_verification_token_expires_at;

    return {
      user: rowToUser(row),
      previousTokenHash:
        row.previous_verification_token_hash ?? undefined,
      previousTokenExpiresAt:
        previousExpiry == null
          ? undefined
          : new Date(previousExpiry).toISOString(),
    };
  },

  async restoreEmailVerificationTokenIfCurrent(
    email: string,
    currentTokenHash: string,
    previousTokenHash?: string,
    previousTokenExpiresAt?: string,
  ): Promise<boolean> {
    const result = await getPool().query(
      `UPDATE users
       SET verification_token = NULL,
           verification_token_hash = $3,
           verification_token_expires_at = $4
       WHERE LOWER(email) = LOWER($1)
         AND verification_token_hash = $2
         AND COALESCE(email_verified, FALSE) = FALSE`,
      [
        email,
        currentTokenHash,
        previousTokenHash ?? null,
        previousTokenExpiresAt ?? null,
      ],
    );

    return (result.rowCount ?? 0) === 1;
  },
  async issuePasswordResetToken(
    email: string,
    tokenHash: string,
    expiresAt: Date,
  ): Promise<UserRecord | null> {
    const result = await getPool().query<UserRow>(
      `UPDATE users
       SET password_reset_token_hash = $2,
           password_reset_token_expires_at = $3
       WHERE LOWER(email) = LOWER($1)
         AND COALESCE(email_verified, FALSE) = TRUE
       RETURNING *`,
      [email, tokenHash, expiresAt.toISOString()],
    );

    if (!result.rowCount) {
      return null;
    }

    return rowToUser(result.rows[0]);
  },

  async consumePasswordResetToken(
    tokenHash: string,
    passwordHash: string,
    now: Date,
  ): Promise<UserRecord | null> {
    const result = await getPool().query<UserRow>(
      `UPDATE users
       SET password_hash = $2,
           password_reset_token_hash = NULL,
           password_reset_token_expires_at = NULL
       WHERE password_reset_token_hash = $1
         AND password_reset_token_expires_at > $3
       RETURNING *`,
      [tokenHash, passwordHash, now.toISOString()],
    );

    if (!result.rowCount) {
      return null;
    }

    return rowToUser(result.rows[0]);
  },

  async readPosts(): Promise<PostRecord[]> {
    const result = await getPool().query(
      "SELECT * FROM posts ORDER BY created_at DESC",
    );
    return result.rows.map(rowToPost);
  },

  async writePosts(posts: PostRecord[]): Promise<void> {
    const client = await getPool().connect();

    try {
      await client.query("BEGIN");

      for (const post of posts) {
        await client.query(
          `INSERT INTO posts (
            id, author_id, author_name, author_email, text, created_at,
            likes, comments, media_url, media_type,
            constitutional_receipt_id, constitutional_decision,
            constitutional_hash, constitutional_runtime_version,
            kge_reasoning_trace_id, kge_trace_hash, kge_claim_id,
            kge_reasoning_decision, kge_reasoning_score,
            kge_reasoning_explanation, kge_reasoning_summary,
            kge_concepts, kge_node_count, kge_relation_count,
            kge_evidence_count
          ) VALUES (
            $1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9,$10,
            $11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,
            $22::jsonb,$23,$24,$25
          )
          ON CONFLICT (id) DO UPDATE SET
            author_id = EXCLUDED.author_id,
            author_name = EXCLUDED.author_name,
            author_email = EXCLUDED.author_email,
            text = EXCLUDED.text,
            created_at = EXCLUDED.created_at,
            likes = EXCLUDED.likes,
            comments = EXCLUDED.comments,
            media_url = EXCLUDED.media_url,
            media_type = EXCLUDED.media_type,
            constitutional_receipt_id = EXCLUDED.constitutional_receipt_id,
            constitutional_decision = EXCLUDED.constitutional_decision,
            constitutional_hash = EXCLUDED.constitutional_hash,
            constitutional_runtime_version = EXCLUDED.constitutional_runtime_version,
            kge_reasoning_trace_id = EXCLUDED.kge_reasoning_trace_id,
            kge_trace_hash = EXCLUDED.kge_trace_hash,
            kge_claim_id = EXCLUDED.kge_claim_id,
            kge_reasoning_decision = EXCLUDED.kge_reasoning_decision,
            kge_reasoning_score = EXCLUDED.kge_reasoning_score,
            kge_reasoning_explanation = EXCLUDED.kge_reasoning_explanation,
            kge_reasoning_summary = EXCLUDED.kge_reasoning_summary,
            kge_concepts = EXCLUDED.kge_concepts,
            kge_node_count = EXCLUDED.kge_node_count,
            kge_relation_count = EXCLUDED.kge_relation_count,
            kge_evidence_count = EXCLUDED.kge_evidence_count`,
          [
            post.id,
            post.authorId ?? null,
            post.authorName,
            post.authorEmail,
            post.text,
            post.createdAt,
            JSON.stringify(post.likes ?? []),
            JSON.stringify(post.comments ?? []),
            post.mediaUrl ?? null,
            post.mediaType ?? null,
            post.constitutionalReceiptId ?? null,
            post.constitutionalDecision ?? null,
            post.constitutionalHash ?? null,
            post.constitutionalRuntimeVersion ?? null,
            post.kgeReasoningTraceId ?? null,
            post.kgeTraceHash ?? null,
            post.kgeClaimId ?? null,
            post.kgeReasoningDecision ?? null,
            post.kgeReasoningScore ?? null,
            post.kgeReasoningExplanation ?? null,
            post.kgeReasoningSummary ?? null,
            JSON.stringify(post.kgeConcepts ?? []),
            post.kgeNodeCount ?? null,
            post.kgeRelationCount ?? null,
            post.kgeEvidenceCount ?? null,
          ],
        );
      }

      await client.query("COMMIT");
    } catch (error) {
      await client.query("ROLLBACK");
      throw error;
    } finally {
      client.release();
    }
  },

  async consumeEmailVerificationToken(
    tokenHash: string,
    rawToken: string,
    now: Date,
  ): Promise<UserRecord | null> {
    const result = await getPool().query<UserRow>(
      `UPDATE users
       SET email_verified = TRUE,
           verification_token = NULL,
           verification_token_hash = NULL,
           verification_token_expires_at = NULL
       WHERE COALESCE(email_verified, FALSE) = FALSE
         AND (
           verification_token_hash = $1
           OR verification_token = $2
         )
         AND (
           verification_token_expires_at IS NULL
           OR verification_token_expires_at > $3
         )
       RETURNING *`,
      [tokenHash, rawToken, now.toISOString()],
    );

    if (!result.rowCount) {
      return null;
    }

    return rowToUser(result.rows[0]);
  },
};
