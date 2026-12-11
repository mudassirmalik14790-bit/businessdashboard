import os
import sqlite3
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = "business.db"
CURRENCY = "$"  # change to "Rs" etc.

st.set_page_config(page_title="Business Dashboard", page_icon="📊", layout="wide")


# ---------------------------------------------------------------- database
def get_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    with get_conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                type TEXT NOT NULL,          -- Income or Expense
                category TEXT,
                amount REAL NOT NULL,
                note TEXT
            )"""
        )


def load_data() -> pd.DataFrame:
    with get_conn() as c:
        df = pd.read_sql_query("SELECT * FROM transactions ORDER BY date DESC", c)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df


def add_transaction(d, ttype, category, amount, note):
    with get_conn() as c:
        c.execute(
            "INSERT INTO transactions (date, type, category, amount, note) VALUES (?,?,?,?,?)",
            (str(d), ttype, category, float(amount), note),
        )


def delete_transaction(tid: int):
    with get_conn() as c:
        c.execute("DELETE FROM transactions WHERE id = ?", (tid,))


# --------------------------------------------------------------- analytics
def monthly_summary(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["month"] = d["date"].dt.to_period("M").dt.to_timestamp()
    m = d.pivot_table(
        index="month", columns="type", values="amount", aggfunc="sum", fill_value=0
    )
    for col in ["Income", "Expense"]:
        if col not in m.columns:
            m[col] = 0.0
    m["Profit"] = m["Income"] - m["Expense"]
    m["Revenue Growth %"] = m["Income"].pct_change() * 100
    m["Profit Growth %"] = m["Profit"].pct_change() * 100
    m = m.replace([float("inf"), float("-inf")], pd.NA)
    return m.reset_index()


def fmt_money(x):
    return f"{CURRENCY}{x:,.0f}"


def fmt_pct(x):
    return "n/a" if pd.isna(x) else f"{x:+.1f}%"


# --------------------------------------------------------------------- AI
def get_groq_key():
    try:
        key = st.secrets["GROQ_API_KEY"]
        if key:
            return key
    except Exception:
        pass
    return os.getenv("GROQ_API_KEY")


def ask_groq(question: str, context: str) -> str:
    from groq import Groq

    client = Groq(api_key=get_groq_key())
    resp = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        temperature=0.3,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a concise business analyst. Use ONLY the data given. "
                    "Give clear insights, growth observations, risks and 3 practical "
                    "recommendations. If data is insufficient, say so."
                ),
            },
            {"role": "user", "content": f"Business data:\n{context}\n\nQuestion: {question}"},
        ],
    )
    return resp.choices[0].message.content


# ------------------------------------------------------------------- UI
init_db()
st.title("📊 Business Dashboard")

# ---- sidebar: add data
with st.sidebar:
    st.header("Add transaction")
    with st.form("add_form", clear_on_submit=True):
        d = st.date_input("Date", value=date.today())
        ttype = st.selectbox("Type", ["Income", "Expense"])
        category = st.text_input("Category", placeholder="Sales, Rent, Salaries...")
        amount = st.number_input("Amount", min_value=0.0, step=100.0)
        note = st.text_input("Note (optional)")
        if st.form_submit_button("Save"):
            if amount > 0:
                add_transaction(d, ttype, category.strip() or "General", amount, note)
                st.success("Saved")
                st.rerun()
            else:
                st.warning("Amount must be greater than 0")

    st.divider()
    st.header("Import CSV")
    st.caption("Columns: date, type (Income/Expense), category, amount, note")
    up = st.file_uploader("CSV file", type="csv")
    if up is not None and st.button("Import"):
        try:
            imp = pd.read_csv(up)
            imp.columns = [c.strip().lower() for c in imp.columns]
            imp["date"] = pd.to_datetime(imp["date"]).dt.date
            imp["type"] = imp["type"].str.strip().str.capitalize()
            for _, r in imp.iterrows():
                add_transaction(
                    r["date"], r["type"], r.get("category", "General"),
                    r["amount"], r.get("note", ""),
                )
            st.success(f"Imported {len(imp)} rows")
            st.rerun()
        except Exception as e:
            st.error(f"Import failed: {e}")

df = load_data()

if df.empty:
    st.info("No data yet. Add your first transaction from the sidebar or import a CSV.")
    st.stop()

# ---- filters
min_d, max_d = df["date"].min().date(), df["date"].max().date()
c1, c2 = st.columns(2)
start = c1.date_input("From", min_d, min_value=min_d, max_value=max_d)
end = c2.date_input("To", max_d, min_value=min_d, max_value=max_d)
fdf = df[(df["date"].dt.date >= start) & (df["date"].dt.date <= end)]

if fdf.empty:
    st.warning("No data in this date range.")
    st.stop()

monthly = monthly_summary(fdf)

# ---- KPIs
total_in = fdf.loc[fdf["type"] == "Income", "amount"].sum()
total_out = fdf.loc[fdf["type"] == "Expense", "amount"].sum()
profit = total_in - total_out
margin = (profit / total_in * 100) if total_in else float("nan")

k1, k2, k3, k4 = st.columns(4)
k1.metric("Revenue", fmt_money(total_in))
k2.metric("Expenses", fmt_money(total_out))
k3.metric("Profit", fmt_money(profit))
k4.metric("Profit margin", "n/a" if pd.isna(margin) else f"{margin:.1f}%")

if len(monthly) >= 2:
    last, prev = monthly.iloc[-1], monthly.iloc[-2]
    g1, g2, g3 = st.columns(3)
    g1.metric(
        f"Revenue ({last['month']:%b %Y})", fmt_money(last["Income"]),
        fmt_pct(last["Revenue Growth %"]),
    )
    g2.metric(
        f"Expenses ({last['month']:%b %Y})", fmt_money(last["Expense"]),
        fmt_pct((last["Expense"] / prev["Expense"] - 1) * 100 if prev["Expense"] else float("nan")),
        delta_color="inverse",
    )
    g3.metric(
        f"Profit ({last['month']:%b %Y})", fmt_money(last["Profit"]),
        fmt_pct(last["Profit Growth %"]),
    )
else:
    st.caption("Add data for at least two months to see growth ratios.")

# ---- charts
tab1, tab2, tab3, tab4 = st.tabs(["Trends", "Categories", "Data", "🤖 AI assistant"])

with tab1:
    long = monthly.melt(
        id_vars="month", value_vars=["Income", "Expense", "Profit"],
        var_name="Metric", value_name="Amount",
    )
    st.plotly_chart(
        px.line(long, x="month", y="Amount", color="Metric", markers=True,
                title="Monthly revenue, expenses and profit"),
        use_container_width=True,
    )
    gr = monthly.dropna(subset=["Revenue Growth %"])
    if not gr.empty:
        st.plotly_chart(
            px.bar(gr, x="month", y="Revenue Growth %", title="Revenue growth % (month over month)"),
            use_container_width=True,
        )
    st.dataframe(monthly, use_container_width=True, hide_index=True)

with tab2:
    a, b = st.columns(2)
    inc = fdf[fdf["type"] == "Income"].groupby("category", as_index=False)["amount"].sum()
    exp = fdf[fdf["type"] == "Expense"].groupby("category", as_index=False)["amount"].sum()
    if not inc.empty:
        a.plotly_chart(px.pie(inc, names="category", values="amount", title="Income by category"),
                       use_container_width=True)
    if not exp.empty:
        b.plotly_chart(px.pie(exp, names="category", values="amount", title="Expenses by category"),
                       use_container_width=True)

with tab3:
    st.dataframe(fdf, use_container_width=True, hide_index=True)
    col_a, col_b = st.columns([1, 3])
    del_id = col_a.number_input("Delete row by id", min_value=0, step=1)
    if col_a.button("Delete") and del_id:
        delete_transaction(int(del_id))
        st.rerun()
    col_b.download_button(
        "Download CSV", fdf.to_csv(index=False).encode(), "business_data.csv", "text/csv"
    )

with tab4:
    if not get_groq_key():
        st.warning(
            "Add GROQ_API_KEY in .streamlit/secrets.toml (local) or in the Streamlit "
            "Cloud app's Secrets settings."
        )
    else:
        cat_text = fdf.groupby(["type", "category"])["amount"].sum().to_string()
        context = (
            f"Currency: {CURRENCY}\nMonthly summary:\n{monthly.round(1).to_string(index=False)}"
            f"\n\nTotals by category:\n{cat_text}"
        )
        if st.button("Generate business insights"):
            with st.spinner("Analyzing..."):
                st.markdown(ask_groq("Give me a summary of growth, problems and recommendations.", context))
        q = st.text_input("Or ask a question", placeholder="Why did profit drop last month?")
        if q:
            with st.spinner("Thinking..."):
                st.markdown(ask_groq(q, context))
