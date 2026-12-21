import { ChatBot } from "../../components/ChatBot";

export default function KmsPage() {
  return (
    <div style={{ padding: "24px 32px" }}>
      <div style={{ marginBottom: 24 }}>
        <h1 style={{ margin: "0 0 4px", fontSize: 20, fontWeight: 700 }}>KMS Knowledge Search</h1>
        <p style={{ margin: 0, fontSize: 14, color: "#6b7280" }}>
          Ask a question to search related documents and get an AI answer.
        </p>
      </div>
      <ChatBot />
    </div>
  );
}
