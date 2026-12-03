import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Mail, User, Lock, ShieldCheck, ArrowRight } from "lucide-react";
import "./Auth.css";
import { useAuth } from "./authContext";

export default function Register() {
  const navigate = useNavigate();
  const { register } = useAuth();
  const [form, setForm] = useState({ full_name: "", username: "", email: "", password: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const fields = [
    { id: "full_name", label: "Full Name", icon: <User size={18} />, placeholder: "John Doe", type: "text" },
    { id: "username", label: "Username", icon: <User size={18} />, placeholder: "johndoe", type: "text" },
    { id: "email", label: "Email Address", icon: <Mail size={18} />, placeholder: "john@example.com", type: "email" },
    { id: "password", label: "Password", icon: <Lock size={18} />, placeholder: "••••••••", type: "password" },
  ];

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await register({
        full_name: form.full_name,
        username: form.username,
        email: form.email,
        password: form.password,
      });
      navigate("/dashboard");
    } catch (err) {
      setError(err.message || "Registration failed. Please try again.");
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
          <h1>Create account</h1>
          <p>Join LANDGUARD AI to monitor landslide risk in your region.</p>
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
                  type={field.type}
                  value={form[field.id]}
                  onChange={(e) => setForm({ ...form, [field.id]: e.target.value })}
                  placeholder={field.placeholder}
                  required
                  autoComplete={field.id === "password" ? "new-password" : "on"}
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
            {loading ? <span><ArrowRight size={16} className="spin" /> Creating account...</span> : <span>Create account</span>}
          </button>
        </form>

        <div className="auth-footer">
          <p>Already have an account?</p>
          <button type="button" className="auth-link-button" onClick={() => navigate("/login")}>
            Sign in
          </button>
        </div>
      </div>
    </div>
  );
}
