import { verifyMeritzCredentials } from "@/api/assets";
import { createCredentialVerify } from "@/hooks/createCredentialVerify";

export const useMeritzCredentialVerify = createCredentialVerify(
  (appKey: string, appSecret: string) =>
    verifyMeritzCredentials({ meritz_app_key: appKey, meritz_app_secret: appSecret }),
);
