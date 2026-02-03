// script.js

const form = document.getElementById("diet-form");
const resultDiv = document.getElementById("result");

console.log("✅ script.js loaded");

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  console.log("🚀 Form submitted");

  const data = {
    age: Number(document.getElementById("age").value),
    height_cm: Number(document.getElementById("height").value),
    weight_kg: Number(document.getElementById("weight").value),
    gender: document.getElementById("gender").value,
    activity_level: document.getElementById("activity").value,
    goal: document.getElementById("goal").value
  };

  try {
    const response = await fetch("http://localhost:8000/diet-plan", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify(data)
    });

    const plan = await response.json();
    console.log("✅ Backend response:", plan);

    resultDiv.innerHTML = `
      <h2>Your Diet Plan</h2>
      <p><strong>Calories:</strong> ${plan.calories}</p>
      <p><strong>Breakfast:</strong> ${plan.breakfast}</p>
      <p><strong>Lunch:</strong> ${plan.lunch}</p>
      <p><strong>Dinner:</strong> ${plan.dinner}</p>
      <p><strong>Snacks:</strong> ${plan.snacks}</p>
      <p>${plan.explanation}</p>
    `;
  } catch (error) {
    console.error("❌ Error connecting to backend:", error);
    resultDiv.innerHTML = "<p style='color:red;'>Failed to generate diet plan</p>";
  }
});