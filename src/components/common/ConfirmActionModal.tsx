import React from "react";
import { ConfirmModal } from "@decky/ui";
import { t } from "../../i18n/i18n";

interface ConfirmActionModalProps {
  title?: string;
  description: string;
  onConfirm: () => void;
  closeModal?: () => void;
}

export const ConfirmActionModal: React.FC<ConfirmActionModalProps> = ({
  title,
  description,
  onConfirm,
  closeModal,
}) => {
  return (
    <ConfirmModal
      strTitle={title ?? t("confirm_title")}
      strDescription={description}
      strOKButtonText={t("btn_confirm")}
      strCancelButtonText={t("btn_cancel")}
      onOK={() => {
        onConfirm();
        closeModal?.();
      }}
      onCancel={() => closeModal?.()}
    />
  );
};
