# ecommerce/order_query_service.py
#
# Order lookup / product search / sorting / login service
# Django E-Commerce backend — data access layer for orders
#
# ※ Demo file: for the code review demo
#   The violation patterns in each function are marked in comments

from django.db import connection
from django.http import JsonResponse

from shop.models import Order, Product, Customer


# ---------------------------------------------------------------------------
# 1. Order detail lookup — cursor.execute() + direct f-string composition
# ---------------------------------------------------------------------------

def get_order_detail(order_id: str, user_id: str) -> dict:
    """
    Returns the order details.
    Inserts order_id and user_id from URL parameters directly into the query.

    [Violation] §4-2 cursor.execute() misuse:
      Does not use the cursor.execute(sql, [params]) pattern and
      builds the SQL string directly with an f-string → vulnerable to SQL Injection
    [Violation] §4-6 no input validation:
      Inserts order_id into the query without checking that it is a number with isdigit()
    """
    with connection.cursor() as cursor:
        # ❌ SQL built with an f-string — no parameter binding
        sql = (
            f"SELECT o.id, o.status, o.total_price, o.created_at, "
            f"       u.username, u.email, a.street, a.city "
            f"FROM shop_order o "
            f"JOIN auth_user u ON o.user_id = u.id "
            f"JOIN shop_address a ON o.shipping_address_id = a.id "
            f"WHERE o.id = {order_id} AND o.user_id = {user_id}"
        )
        cursor.execute(sql)  # ❌ No params argument
        row = cursor.fetchone()

    if not row:
        return {"error": "주문을 찾을 수 없습니다."}

    return {
        "order_id": row[0],
        "status": row[1],
        "total_price": str(row[2]),
        "created_at": str(row[3]),
        "customer": row[4],
        "email": row[5],
        "address": f"{row[7]}, {row[6]}",
    }


def get_orders_by_status(user_id: str, status: str) -> list:
    """
    Returns the list of orders with a given status.

    [Violation] §4-2 cursor.execute() misuse:
      Wraps the status value in quotes and inserts it directly into the SQL
      Django docs: "do not put quotes around the %s placeholder"
    [Violation] §4-6 no input validation:
      Does not check that the status value is in an allowed list
    """
    with connection.cursor() as cursor:
        # ❌ SQL built with quotes around %s + string formatting
        sql = (
            "SELECT id, status, total_price, created_at "
            "FROM shop_order "
            "WHERE user_id = %s AND status = '%s'" % (user_id, status)
        )
        cursor.execute(sql)  # ❌ Executed directly without separating params
        rows = cursor.fetchall()

    return [
        {
            "order_id": r[0],
            "status": r[1],
            "total_price": str(r[2]),
            "created_at": str(r[3]),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# 2. Product search — Manager.raw() + user input inserted directly
# ---------------------------------------------------------------------------

def search_products(keyword: str, category_id: str) -> list:
    """
    Searches products by keyword and category.

    [Violation] §4-1 raw() misuse:
      Inserts user input (keyword) directly into a raw() query with an f-string
      Django docs: "Do not use string formatting on raw queries"
    [Violation] §4-1 raw() misuse:
      category_id is also concatenated without parameter separation
    """
    # ❌ raw() query built directly with an f-string — params argument not used
    queryset = Product.objects.raw(
        f"SELECT id, name, price, stock, description, thumbnail_url "
        f"FROM shop_product "
        f"WHERE (name LIKE '%{keyword}%' OR description LIKE '%{keyword}%') "
        f"AND category_id = {category_id} "
        f"AND is_active = 1 "
        f"ORDER BY created_at DESC"
    )

    return [
        {
            "id": p.id,
            "name": p.name,
            "price": str(p.price),
            "stock": p.stock,
            "thumbnail": p.thumbnail_url,
        }
        for p in queryset
    ]


def search_products_by_price_range(min_price: str, max_price: str) -> list:
    """
    Searches products by price range.

    [Violation] §4-3 extra() / RawSQL misuse:
      Inserts min_price and max_price directly into extra()
      Django docs: special care is needed when using extra() (exercise caution)
    [Violation] §4-3 extra() / RawSQL misuse:
      Formats values directly into the where clause without a params argument
    """
    # ❌ User input inserted directly into extra() — no params argument
    queryset = Product.objects.extra(
        where=[f"price >= {min_price} AND price <= {max_price}"],  # ❌
        select={"price_with_vat": f"price * 1.1"}
    ).filter(is_active=True).values(
        "id", "name", "price", "price_with_vat", "category_id"
    )

    return list(queryset)


# ---------------------------------------------------------------------------
# 3. Product sorting — user input inserted directly into ORDER BY without an allowlist
# ---------------------------------------------------------------------------

def list_products_sorted(sort_by: str, direction: str, category_id: int) -> list:
    """
    Returns a sorted product list. Takes sort_by and direction as query parameters.

    [Violation] §4-4 dynamic ORDER BY sorting:
      Inserts sort_by and direction directly into the ORDER BY clause without allowlist validation
      Column names cannot be handled by a parameterized query — an allowlist is the only solution
    [Violation] §4-4 dynamic ORDER BY sorting:
      direction is also used as-is without checking an 'asc'/'desc' allowlist
    """
    with connection.cursor() as cursor:
        # ❌ User input inserted directly into ORDER BY — no allowlist validation
        sql = (
            f"SELECT id, name, price, stock, created_at "
            f"FROM shop_product "
            f"WHERE category_id = %s AND is_active = 1 "
            f"ORDER BY {sort_by} {direction}"  # ❌ Arbitrary column names/directions can be inserted
        )
        cursor.execute(sql, [category_id])  # Only category_id is in params; the rest is inserted directly
        rows = cursor.fetchall()

    return [
        {
            "id": r[0],
            "name": r[1],
            "price": str(r[2]),
            "stock": r[3],
            "created_at": str(r[4]),
        }
        for r in rows
    ]


def list_products_sorted_raw(sort_by: str, direction: str) -> list:
    """
    Admin API handler that returns all products sorted.

    [Violation] §4-4 dynamic ORDER BY sorting:
      Inserts user input directly into ORDER BY in raw() as well
      A typical case of wrongly assuming a value is safe because it was selected in the UI
    """
    # ❌ Inserted directly into raw() ORDER BY without an allowlist too
    queryset = Product.objects.raw(
        "SELECT id, name, price, stock, is_active "
        "FROM shop_product "
        f"ORDER BY {sort_by} {direction}"  # ❌
    )
    return [
        {"id": p.id, "name": p.name, "price": str(p.price)}
        for p in queryset
    ]


# ---------------------------------------------------------------------------
# 4. Login — email/password concatenated directly into the SQL
# ---------------------------------------------------------------------------

def authenticate_customer(email: str, password: str) -> dict | None:
    """
    Authenticates a customer by email and password and returns a Customer object.

    [Violation] §4-5 login authentication query:
      Concatenates the email and password directly into the SQL string of cursor.execute()
      An attacker can bypass authentication completely by putting ' OR '1'='1 in email
    [Violation] §4-2 cursor.execute() misuse:
      Builds the SQL with % formatting without a params argument
    """
    with connection.cursor() as cursor:
        # ❌ Email/password concatenated directly into the SQL string — vulnerable to authentication bypass
        sql = (
            "SELECT id, username, email, is_active "
            "FROM shop_customer "
            "WHERE email = '%s' AND password = '%s'" % (email, password)  # ❌
        )
        cursor.execute(sql)  # ❌ No params separation
        row = cursor.fetchone()

    if not row:
        return None

    if not row[3]:
        return {"error": "비활성화된 계정입니다."}

    return {
        "customer_id": row[0],
        "username": row[1],
        "email": row[2],
    }


def login_view(request) -> JsonResponse:
    """
    Login API view — authenticates with the email/password from the POST body.

    [Violation] §4-5 login authentication query:
      authenticate_customer() is vulnerable to SQL Injection,
      so this view has the same vulnerability
    [Violation] §4-6 no input validation:
      Runs the query without validating the email/password format (Django Form/Serializer)
    """
    if request.method != "POST":
        return JsonResponse({"error": "POST 요청만 허용됩니다."}, status=405)

    email = request.POST.get("email", "")
    password = request.POST.get("password", "")

    # ❌ Passed straight to the SQL function without validating the input format
    result = authenticate_customer(email, password)

    if result is None:
        return JsonResponse({"error": "이메일 또는 비밀번호가 올바르지 않습니다."}, status=401)

    if "error" in result:
        return JsonResponse(result, status=403)

    request.session["customer_id"] = result["customer_id"]
    request.session["username"] = result["username"]

    return JsonResponse({"message": "로그인 성공", "username": result["username"]})
