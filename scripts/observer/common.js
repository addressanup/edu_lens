"use strict";
const byId = id => document.getElementById(id);
const create = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
};
const button = (label, onClick, className) => {
  const item = create("button", label, className);
  item.type = "button";
  item.addEventListener("click", onClick);
  return item;
};
const body = byId("body");

function download(name, contents) {
  const data = new Blob([contents], {type: "application/json"});
  const link = create("a");
  link.href = URL.createObjectURL(data);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
function sameKeys(left, right) {
  return left && typeof left === "object" && !Array.isArray(left) &&
    Object.keys(left).length === Object.keys(right).length && Object.keys(right).every(key => has(left, key));
}
