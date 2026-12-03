import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Mail, User, Lock, ArrowRight, ShieldCheck } from "lucide-react";
import "./Auth.css";
import { useAuth } from "./authContext";

export default function Login() {
  const navigate = useNavigate();
  const { login } = useAuth();
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const fields = [
    { id: "username", label: "Username", icon: <User size={18} />, placeholder: "Enter your username" },
    { id: "password", label: "Password", icon: <Lock size={18} />, type: "password", placeholder: "Enter your password" },
  ];

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await login({ username: form.username, password: form.password });
      navigate("/dashboard");
    } catch (err) {
      setError(err.message || "Login failed. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-header">
          <div className="brand-mark">
            <ShieldCheck size={32} strokeWidth={2.5} />
          </div>
          <h1>Welcome back</h1>
          <p>Sign in to access your landslide risk dashboard.</p>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {fields.map((field) => (
            <div key={field.id} className="form-group">
              <label className="form-label">{field.label}</label>
              <div className="input-wrapper">
                <span className="input-icon">{field.icon}</span>
                <input
                  id={field.id}
                  name={field.id}
                  type={field.type ?? "text"}
                  value={form[field.id]}
                  onChange={(e) => setForm({ ...form, [field.id]: e.target.value })}
                  placeholder={field.placeholder}
                  required
                  autoComplete={field.id === "password" ? "current-password" : "username"}
                />
              </div>
            </div>
          ))}

          {error && (
            <div className="auth-error">
              <span>&#x26A0;</span> {error}
            </div>
          )}

          <button type="submit" className="auth-button" disabled={loading}>
            {loading ? <span><ArrowRight size={16} className="spin" /> Signing in...</span> : <span>Sign in</span>}
          </button>
        </form>

        <div className="auth-footer">
          <p>Don't have an account?</p>
          <button type="button" className="auth-link-button" onClick={() => navigate("/register")}>
            Create an account
          </button>
        </div>
      </div>
    </div>
  );
}
