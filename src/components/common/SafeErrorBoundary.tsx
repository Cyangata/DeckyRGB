import React from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { t } from "../../i18n/i18n";

interface Props {
  children: React.ReactNode;
}

interface State {
  hasError: boolean;
}

export class SafeErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(): void {
    // Error is contained within DeckyRGB panel; SteamOS QAM remains stable.
  }

  render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <PanelSection title={t("error_boundary_title")}>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => this.setState({ hasError: false })}
            >
              {t("error_boundary_btn")}
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      );
    }
    return this.props.children;
  }
}
