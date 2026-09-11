import assert from "node:assert/strict";
import test from "node:test";

import {
  CKERNELClientError,
  resolveCKERNELBaseUrl,
} from "../../lib/ckernel/client";

test(
  "production requires CKERNEL_URL",
  () => {
    assert.throws(
      () =>
        resolveCKERNELBaseUrl({
          NODE_ENV: "production",
        }),
      (error: unknown) => {
        assert.ok(
          error instanceof CKERNELClientError,
        );

        assert.equal(
          error.message,
          "CKERNEL_URL is required in production.",
        );

        return true;
      },
    );
  },
);

test(
  "production rejects blank CKERNEL_URL",
  () => {
    assert.throws(
      () =>
        resolveCKERNELBaseUrl({
          NODE_ENV: "production",
          CKERNEL_URL: "   ",
        }),
      CKERNELClientError,
    );
  },
);

test(
  "production uses configured CKERNEL_URL and removes trailing slashes",
  () => {
    assert.equal(
      resolveCKERNELBaseUrl({
        NODE_ENV: "production",
        CKERNEL_URL:
          "https://ckernel.example.com///",
      }),
      "https://ckernel.example.com",
    );
  },
);

test(
  "development defaults to localhost",
  () => {
    assert.equal(
      resolveCKERNELBaseUrl({
        NODE_ENV: "development",
      }),
      "http://127.0.0.1:8080",
    );
  },
);

test(
  "development honors explicit CKERNEL_URL",
  () => {
    assert.equal(
      resolveCKERNELBaseUrl({
        NODE_ENV: "development",
        CKERNEL_URL:
          "http://localhost:9090/",
      }),
      "http://localhost:9090",
    );
  },
);

test(
  "NEXT_PUBLIC_CKERNEL_URL cannot configure the runtime",
  () => {
    const environment = {
      NODE_ENV: "production",
      NEXT_PUBLIC_CKERNEL_URL:
        "https://public.example.com",
    };

    assert.throws(
      () =>
        resolveCKERNELBaseUrl(
          environment,
        ),
      CKERNELClientError,
    );
  },
);
